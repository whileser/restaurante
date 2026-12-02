import csv
import json
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from urllib.parse import urlencode

import bcrypt
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods

from .models import (
    CodigoPromocional,
    Cliente,
    Comanda,
    EstoqueProduto,
    FidelidadeConfig,
    FidelidadeResgate,
    ItemVenda,
    PagSeguroConfig,
    Produto,
    ProdutoVenda,
    ProdutoVendaEstoque,
    Usuario,
    UsuarioPermissao,
    Venda,
)

logger = logging.getLogger(__name__)
MODULES = {
    "home": "Início",
    "estoque": "Estoque",
    "comanda": "Comandas",
    "cliente": "Clientes",
    "produtovenda": "Produtos de venda",
    "venda": "Vendas",
    "ponto": "Pontos de fidelidade",
    "fidelidade": "Configuração de fidelidade",
    "pagseguro": "Configuração de pagamentos",
    "pedido": "Acompanhar pedidos",
    "usuario": "Usuários",
}


def module_required(module):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            user_id = request.session.get("user_id")
            if not user_id:
                return redirect("login")
            if not request.session.get("user_access_total") and module not in request.session.get(
                "user_permissions", []
            ):
                return render(
                    request,
                    "restaurante/403.html",
                    status=403,
                )
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def decimal_value(value, label, minimum=None):
    try:
        result = Decimal(str(value).replace(",", "."))
    except (InvalidOperation, TypeError):
        raise ValueError(f"Informe um valor válido para {label}.")
    if not result.is_finite() or (minimum is not None and result < minimum):
        raise ValueError(f"Informe um valor válido para {label}.")
    return result


def current_config():
    return FidelidadeConfig.objects.filter(pk=1).first()


def loyalty_goal(config):
    if not config:
        return Decimal("10")
    return Decimal(config.meta_fidelidade or config.compras_necessarias or 10)


def bcrypt_verify(password, stored_hash):
    encoded = stored_hash.encode("utf-8")
    if encoded.startswith(b"$2y$"):
        encoded = b"$2b$" + encoded[4:]
    try:
        return bcrypt.checkpw(password.encode("utf-8"), encoded)
    except ValueError:
        return False


def bcrypt_hash(password):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def available_after_login(request, user):
    permissions = list(
        UsuarioPermissao.objects.filter(usuario_id=user.pk, permitido=True)
        .values_list("modulo", flat=True)
    )
    request.session.cycle_key()
    request.session["user_id"] = user.pk
    request.session["user_name"] = user.nome
    request.session["user_access_total"] = bool(user.acesso_total)
    request.session["user_permissions"] = [permission.lower() for permission in permissions]
    rotate_token(request)
    if user.acesso_total:
        return redirect("home")
    route_by_module = {
        "home": "home",
        "estoque": "estoque",
        "comanda": "comandas",
        "cliente": "clientes",
        "produtovenda": "produtos",
        "venda": "vendas",
        "ponto": "pontos",
        "fidelidade": "fidelidade",
        "pagseguro": "pagamentos",
        "pedido": "pedidos",
        "usuario": "usuarios",
    }
    for module in route_by_module:
        if module in request.session["user_permissions"]:
            return redirect(route_by_module[module])
    return redirect("login")


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.session.get("user_id"):
        return redirect("home")
    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("senha", "")
        user = Usuario.objects.filter(email=email).first()
        error = "E-mail ou senha inválidos."
        if not email or not password:
            error = "Preencha e-mail e senha."
        elif user:
            if user.bloqueado_ate and user.bloqueado_ate > timezone.now():
                remaining = max(1, int((user.bloqueado_ate - timezone.now()).total_seconds() // 60) + 1)
                error = f"Conta bloqueada. Tente novamente em aproximadamente {remaining} minuto(s)."
            else:
                if user.bloqueado_ate:
                    Usuario.objects.filter(pk=user.pk).update(tentativas_login=0, bloqueado_ate=None)
                    user.tentativas_login = 0
                if not user.ativo:
                    error = "Este usuário está desativado e não pode acessar o sistema."
                elif bcrypt_verify(password, user.senha):
                    Usuario.objects.filter(pk=user.pk).update(tentativas_login=0, bloqueado_ate=None)
                    return available_after_login(request, user)
                else:
                    attempts = user.tentativas_login + 1
                    if attempts >= 10:
                        Usuario.objects.filter(pk=user.pk).update(
                            tentativas_login=0,
                            bloqueado_ate=timezone.now() + timedelta(minutes=15),
                        )
                        error = "Você excedeu o limite de tentativas. A conta foi bloqueada por 15 minutos."
                    else:
                        Usuario.objects.filter(pk=user.pk).update(tentativas_login=F("tentativas_login") + 1)
                        error = f"E-mail ou senha inválidos. Restam {10 - attempts} tentativa(s)."
        messages.error(request, error)
    return render(request, "restaurante/login.html")


@require_POST
def logout_view(request):
    request.session.flush()
    return redirect("login")


@module_required("home")
def home(request):
    today = timezone.localdate()
    today_sales = Venda.objects.filter(status="FINALIZADA", data_venda__date=today)
    config = current_config()
    return render(
        request,
        "restaurante/dashboard.html",
        {
            "customer_count": Cliente.objects.count(),
            "today_count": today_sales.count(),
            "today_total": today_sales.aggregate(total=Sum("valor"))["total"] or Decimal("0"),
            "eligible_count": Cliente.objects.filter(
                status="ATIVO", pontos_fidelidade__gte=loyalty_goal(config)
            ).count(),
            "recent_sales": Venda.objects.filter(status="FINALIZADA")
            .select_related("cliente", "produto")[:8],
        },
    )


def filtered_list(request, queryset, fields, create_url, title, module, status_filter=True):
    status = request.GET.get("status", "").upper()
    search = request.GET.get("busca", "").strip()
    if status_filter and status in {"ATIVO", "INATIVO"}:
        queryset = queryset.filter(status=status)
    if search:
        conditions = Q()
        for field in fields:
            conditions |= Q(**{f"{field}__icontains": search})
        queryset = queryset.filter(conditions)
    return render(
        request,
        "restaurante/list.html",
        {
            "title": title,
            "records": queryset,
            "create_url": create_url,
            "status_filter": status_filter,
            "selected_status": status,
            "search": search,
            "module": module,
        },
    )


@module_required("cliente")
def clientes(request):
    return filtered_list(
        request,
        Cliente.objects.all(),
        ["nome", "cpf", "telefone"],
        "cliente_novo",
        "Clientes",
        "clientes",
    )


@module_required("cliente")
@require_http_methods(["GET", "POST"])
def cliente_form(request, pk=None):
    record = get_object_or_404(Cliente, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        cpf = re.sub(r"\D", "", request.POST.get("cpf", ""))
        telefone = re.sub(r"[^0-9()\-\s]", "", request.POST.get("telefone", ""))
        status = request.POST.get("status", "ATIVO").upper()
        if not nome or len(nome) > 150 or not telefone:
            messages.error(request, "Informe nome (até 150 caracteres) e telefone.")
        elif cpf and len(cpf) != 11:
            messages.error(request, "CPF inválido. Informe os 11 dígitos.")
        elif status not in {"ATIVO", "INATIVO"}:
            messages.error(request, "Status inválido.")
        else:
            record = record or Cliente()
            record.nome, record.cpf, record.telefone, record.status = nome, cpf or None, telefone, status
            try:
                record.save()
                messages.success(request, "Cliente salvo com sucesso.")
                return redirect("clientes")
            except IntegrityError:
                messages.error(request, "CPF já cadastrado.")
    return render(request, "restaurante/form.html", {
        "title": "Editar cliente" if record else "Novo cliente",
        "cancel_url": "clientes",
        "fields": [
            {"name": "nome", "label": "Nome", "value": getattr(record, "nome", ""), "required": True},
            {"name": "cpf", "label": "CPF", "value": getattr(record, "cpf", "") or ""},
            {"name": "telefone", "label": "Telefone", "value": getattr(record, "telefone", ""), "required": True},
            {"name": "status", "label": "Status", "type": "select", "value": getattr(record, "status", "ATIVO"), "choices": [("ATIVO", "Ativo"), ("INATIVO", "Inativo")]},
        ],
    })


@module_required("cliente")
@require_POST
def cliente_desativar(request, pk):
    Cliente.objects.filter(pk=pk).update(status="INATIVO")
    messages.success(request, "Cliente desativado.")
    return redirect("clientes")


@module_required("estoque")
def estoque(request):
    return filtered_list(
        request, EstoqueProduto.objects.all(), ["nome", "codigo_barras"],
        "estoque_novo", "Estoque", "estoque", True
    )


@module_required("estoque")
@require_http_methods(["GET", "POST"])
def estoque_form(request, pk=None):
    record = get_object_or_404(EstoqueProduto, pk=pk) if pk else None
    if request.method == "POST":
        try:
            nome = request.POST.get("nome", "").strip()
            quantity = int(request.POST.get("quantidade", ""))
            purchase = decimal_value(request.POST.get("valor_compra"), "valor de compra", Decimal("0"))
            days = int(request.POST.get("dias_alerta", ""))
            due_date = request.POST.get("data_validade", "")
            status = request.POST.get("status", "ATIVO").upper()
            barcode = request.POST.get("codigo_barras", "").strip()
            if not nome or len(nome) > 150 or quantity < 0 or days < 1 or days > 365:
                raise ValueError("Confira nome, quantidade e dias de alerta.")
            if len(barcode) > 50 or status not in {"ATIVO", "INATIVO"}:
                raise ValueError("Código de barras ou status inválido.")
            if not due_date:
                raise ValueError("Informe a data de validade.")
            record = record or EstoqueProduto()
            record.nome = nome
            record.codigo_barras = barcode or None
            record.quantidade = quantity
            record.valor_compra = purchase
            record.data_validade = due_date
            record.dias_alerta = days
            record.status = status
            record.save()
            messages.success(request, "Produto do estoque salvo.")
            return redirect("estoque")
        except (ValueError, TypeError) as exc:
            messages.error(request, str(exc))
    return render(request, "restaurante/form.html", {
        "title": "Editar estoque" if record else "Novo produto do estoque",
        "cancel_url": "estoque",
        "fields": [
            {"name": "nome", "label": "Nome", "value": getattr(record, "nome", ""), "required": True},
            {"name": "codigo_barras", "label": "Código de barras", "value": getattr(record, "codigo_barras", "") or ""},
            {"name": "quantidade", "label": "Quantidade", "type": "number", "value": getattr(record, "quantidade", 0), "required": True},
            {"name": "valor_compra", "label": "Valor de compra", "type": "number", "step": "0.01", "value": getattr(record, "valor_compra", "0.00"), "required": True},
            {"name": "data_validade", "label": "Validade", "type": "date", "value": getattr(record, "data_validade", "")},
            {"name": "dias_alerta", "label": "Avisar com quantos dias", "type": "number", "value": getattr(record, "dias_alerta", 5)},
            {"name": "status", "label": "Status", "type": "select", "value": getattr(record, "status", "ATIVO"), "choices": [("ATIVO", "Ativo"), ("INATIVO", "Inativo")]},
        ],
    })


@module_required("estoque")
@require_POST
def estoque_desativar(request, pk):
    EstoqueProduto.objects.filter(pk=pk).update(status="INATIVO")
    messages.success(request, "Produto desativado.")
    return redirect("estoque")


@module_required("comanda")
def comandas(request):
    return filtered_list(
        request, Comanda.objects.all(), ["nome", "codigo_barras"],
        "comanda_nova", "Comandas", "comandas", True
    )


@module_required("comanda")
@require_http_methods(["GET", "POST"])
def comanda_form(request, pk=None):
    record = get_object_or_404(Comanda, pk=pk) if pk else None
    if request.method == "POST":
        nome = request.POST.get("nome", "").strip()
        barcode = request.POST.get("codigo_barras", "").strip()
        status = request.POST.get("status", "ATIVO").upper()
        if not nome or len(nome) > 100 or len(barcode) > 50 or status not in {"ATIVO", "INATIVO"}:
            messages.error(request, "Informe um nome válido e status válido.")
        else:
            record = record or Comanda()
            record.nome = nome
            record.codigo_barras = barcode or None
            record.status = status
            try:
                record.save()
                messages.success(request, "Comanda salva.")
                return redirect("comandas")
            except IntegrityError:
                messages.error(request, "Código de barras já cadastrado.")
    return render(request, "restaurante/form.html", {
        "title": "Editar comanda" if record else "Nova comanda",
        "cancel_url": "comandas",
        "fields": [
            {"name": "nome", "label": "Nome", "value": getattr(record, "nome", ""), "required": True},
            {"name": "codigo_barras", "label": "Código de barras", "value": getattr(record, "codigo_barras", "") or ""},
            {"name": "status", "label": "Status", "type": "select", "value": getattr(record, "status", "ATIVO"), "choices": [("ATIVO", "Ativo"), ("INATIVO", "Inativo")]},
        ],
    })


@module_required("comanda")
@require_POST
def comanda_desativar(request, pk):
    Comanda.objects.filter(pk=pk).update(status="INATIVO")
    messages.success(request, "Comanda desativada.")
    return redirect("comandas")


@module_required("produtovenda")
def produtos(request):
    return filtered_list(
        request, ProdutoVenda.objects.all(),
        ["nome", "descricao", "codigo_barras"], "produto_novo",
        "Produtos de venda", "produtos", True
    )


@module_required("produtovenda")
@require_http_methods(["GET", "POST"])
def produto_form(request, pk=None):
    record = get_object_or_404(ProdutoVenda, pk=pk) if pk else None
    stock = list(EstoqueProduto.objects.filter(status="ATIVO").order_by("nome"))
    current_relations = {
        str(row.produto_estoque_id): str(row.quantidade_consumida)
        for row in ProdutoVendaEstoque.objects.filter(produto_venda_id=pk)
    } if pk else {}
    if request.method == "POST":
        try:
            name = request.POST.get("nome", "").strip()
            amount = decimal_value(request.POST.get("valor_venda"), "valor de venda", Decimal("0"))
            sale_type = request.POST.get("tipo_venda", "UNIDADE").upper()
            status = request.POST.get("status", "ATIVO").upper()
            if not name or len(name) > 150 or sale_type not in {"UNIDADE", "PESO"}:
                raise ValueError("Informe nome e tipo de venda válidos.")
            if status not in {"ATIVO", "INATIVO"}:
                raise ValueError("Status inválido.")
            record = record or ProdutoVenda()
            record.nome = name
            record.descricao = request.POST.get("descricao", "").strip()
            record.codigo_barras = request.POST.get("codigo_barras", "").strip() or None
            record.gera_pontos = "gera_pontos" in request.POST
            record.permite_resgate = "permite_resgate" in request.POST
            record.vender_online = "vender_online" in request.POST
            record.tipo_venda = sale_type
            record.valor_venda = amount
            record.status = status
            with transaction.atomic():
                record.save()
                ProdutoVendaEstoque.objects.filter(produto_venda_id=record.pk).delete()
                for stock_id, consumed in zip(
                    request.POST.getlist("estoque_id"),
                    request.POST.getlist("quantidade_consumida"),
                ):
                    if not stock_id or not consumed:
                        continue
                    quantity = decimal_value(consumed, "consumo", Decimal("0"))
                    if quantity > 0:
                        ProdutoVendaEstoque.objects.create(
                            produto_venda_id=record.pk,
                            produto_estoque_id=int(stock_id),
                            quantidade_consumida=quantity,
                            unidade_medida="kg" if sale_type == "PESO" else "unidade",
                        )
            messages.success(request, "Produto de venda salvo.")
            return redirect("produtos")
        except (ValueError, TypeError, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else "Não foi possível salvar o produto.")
    stock_rows = [
        {"stock": item, "quantity": current_relations.get(str(item.pk), "")}
        for item in stock
    ]
    return render(request, "restaurante/produto_form.html", {
        "title": "Editar produto" if record else "Novo produto de venda",
        "record": record,
        "stock_rows": stock_rows,
    })


@module_required("produtovenda")
@require_POST
def produto_desativar(request, pk):
    ProdutoVenda.objects.filter(pk=pk).update(status="INATIVO")
    messages.success(request, "Produto de venda desativado.")
    return redirect("produtos")


@module_required("fidelidade")
@require_http_methods(["GET", "POST"])
def fidelidade(request):
    config = current_config()
    if request.method == "POST":
        try:
            kind = request.POST.get("tipo_fidelidade", "QUANTIDADE").upper()
            model = request.POST.get("modelo_premio", "PERCENTUAL").upper()
            purchases = int(request.POST.get("compras_necessarias", "10"))
            goal = decimal_value(request.POST.get("meta_fidelidade", purchases), "meta", Decimal("0.01"))
            percentage = decimal_value(request.POST.get("percentual_premio", "10"), "percentual", Decimal("0"))
            if kind not in {"QUANTIDADE", "VALOR"} or model not in {"PERCENTUAL", "MEDIA_ULTIMOS_PRATOS"}:
                raise ValueError("Selecione uma configuração de fidelidade válida.")
            if percentage > 100 or (kind == "QUANTIDADE" and not 1 <= purchases <= 1000):
                raise ValueError("Meta ou percentual fora do limite permitido.")
            if not config:
                config = FidelidadeConfig(pk=1)
            config.tipo_fidelidade = kind
            config.modelo_premio = model
            config.compras_necessarias = purchases if kind == "QUANTIDADE" else max(1, int(goal))
            config.meta_fidelidade = purchases if kind == "QUANTIDADE" else goal
            config.percentual_premio = percentage
            config.beneficio = "Desconto na próxima compra"
            config.save()
            messages.success(request, "Configuração de fidelidade atualizada.")
            return redirect("fidelidade")
        except (ValueError, TypeError) as exc:
            messages.error(request, str(exc))
    return render(request, "restaurante/fidelidade.html", {"config": config})


@module_required("ponto")
def pontos(request):
    config = current_config()
    goal = loyalty_goal(config)
    search = request.GET.get("busca", "").strip()
    state = request.GET.get("filtro", "").upper()
    customers = Cliente.objects.filter(status="ATIVO")
    if search:
        customers = customers.filter(
            Q(nome__icontains=search) | Q(cpf__icontains=search) | Q(telefone__icontains=search)
        )
    if state == "ELEGIVEIS":
        customers = customers.filter(pontos_fidelidade__gte=goal)
    elif state == "PENDENTES":
        customers = customers.filter(pontos_fidelidade__lt=goal)
    return render(request, "restaurante/pontos.html", {
        "customers": customers, "goal": goal, "search": search, "state": state,
    })


@module_required("ponto")
@require_POST
def resgatar_pontos(request):
    try:
        customer_id = int(request.POST.get("cliente_id", ""))
        with transaction.atomic():
            customer = Cliente.objects.select_for_update().get(pk=customer_id, status="ATIVO")
            goal = loyalty_goal(current_config())
            if customer.pontos_fidelidade < goal:
                raise ValueError("Este cliente ainda não atingiu a meta de fidelidade.")
            FidelidadeResgate.objects.create(
                cliente_id=customer.pk, pontos_resgatados=customer.pontos_fidelidade
            )
            Cliente.objects.filter(pk=customer.pk).update(pontos_fidelidade=0)
        messages.success(request, f"Prêmio resgatado para {customer.nome}.")
    except (ValueError, Cliente.DoesNotExist) as exc:
        messages.error(request, str(exc) or "Cliente inválido.")
    return redirect("pontos")


def parse_items(raw):
    try:
        items = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        raise ValueError("Os itens enviados estão inválidos.")
    if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
        raise ValueError("Adicione ao menos um item.")
    return items


def validate_items(items, online=False):
    resolved = []
    total = Decimal("0.00")
    for item in items:
        product = ProdutoVenda.objects.filter(pk=int(item.get("produto_id", 0)), status="ATIVO").first()
        if not product or (online and not product.vender_online):
            raise ValueError("Produto inativo ou não disponível para pedido online.")
        unit_price = Decimal(product.valor_venda)
        if product.tipo_venda == "PESO":
            weight = decimal_value(item.get("peso"), "peso", Decimal("0.001"))
            quantity = Decimal("1")
            item_total = weight * unit_price
        else:
            quantity = decimal_value(item.get("quantidade"), "quantidade", Decimal("0.001"))
            weight = None
            item_total = quantity * unit_price
        resolved.append({
            "product": product, "quantity": quantity, "weight": weight,
            "unit_price": unit_price, "total": item_total,
        })
        total += item_total
    if total <= 0:
        raise ValueError("O total da venda deve ser maior que zero.")
    return resolved, total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def create_sale(items, customer_id=None, fidelity=False, redeem=False, payment="PIX",
                received=Decimal("0"), open_sale_id=None, order_data=None, online=False,
                promo_code=None):
    resolved, total = validate_items(items, online=online)
    points_eligible = sum(
        (row["total"] for row in resolved if row["product"].gera_pontos), Decimal("0")
    )
    redeem_eligible = sum(
        (row["total"] for row in resolved if row["product"].permite_resgate), Decimal("0")
    )
    config = current_config()
    discount = Decimal("0")
    promo_discount = Decimal("0")
    promotion = None
    customer = None
    with transaction.atomic():
        if customer_id:
            customer = Cliente.objects.select_for_update().filter(pk=customer_id, status="ATIVO").first()
            if not customer:
                raise ValueError("Cliente selecionado não está ativo.")
        if fidelity and not customer:
            raise ValueError("Selecione um cliente para usar fidelidade.")
        if redeem:
            goal = loyalty_goal(config)
            if not customer or customer.pontos_fidelidade < goal or redeem_eligible <= 0:
                raise ValueError("Cliente sem saldo ou produtos elegíveis para resgate.")
            if config and config.modelo_premio == "MEDIA_ULTIMOS_PRATOS":
                previous = list(ItemVenda.objects.filter(
                    venda__cliente_id=customer.pk, venda__status="FINALIZADA",
                    produto_venda__gera_pontos=True, produto_venda__tipo_venda="UNIDADE",
                ).order_by("-venda__data_venda").values_list(
                    "quantidade", "valor_unitario"
                )[:100])
                plate_values = []
                for quantity, unit_price in previous:
                    repeats = min(
                        10 - len(plate_values),
                        max(0, int(Decimal(quantity or 0))),
                    )
                    plate_values.extend([Decimal(unit_price)] * repeats)
                    if len(plate_values) >= 10:
                        break
                discount = min(
                    sum(plate_values, Decimal("0")) / len(plate_values)
                    if plate_values else Decimal("0"),
                    redeem_eligible,
                )
            else:
                percent = Decimal(config.percentual_premio if config else 0)
                discount = redeem_eligible * percent / Decimal("100")
            discount = min(discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), total)
            if discount <= 0:
                raise ValueError("Não foi possível calcular o desconto de fidelidade.")
            Cliente.objects.filter(pk=customer.pk).update(
                pontos_fidelidade=F("pontos_fidelidade") - goal
            )
            FidelidadeResgate.objects.create(cliente_id=customer.pk, pontos_resgatados=goal)
        amount_after_loyalty = total - discount
        promo_code = (promo_code or "").strip()
        if promo_code:
            promotion = CodigoPromocional.objects.select_for_update().filter(
                codigo__iexact=promo_code, ativo=True
            ).filter(Q(validade__isnull=True) | Q(validade__gte=timezone.localdate())).first()
            if not promotion:
                raise ValueError("O código promocional é inválido ou expirou.")
            if promotion.limite_usos and promotion.usos >= promotion.limite_usos:
                raise ValueError("O código promocional atingiu o limite de usos.")
            if promotion.valor <= 0:
                raise ValueError("O código promocional não possui um valor válido.")
            if promotion.tipo == "PERCENTUAL":
                promo_discount = amount_after_loyalty * min(
                    Decimal(promotion.valor), Decimal("100")
                ) / Decimal("100")
            else:
                promo_discount = Decimal(promotion.valor)
            promo_discount = min(
                promo_discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                amount_after_loyalty,
            )
        grand_total = (amount_after_loyalty - promo_discount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if payment == "DINHEIRO" and not online:
            if received < grand_total:
                raise ValueError("O valor recebido é menor que o total.")
            change = received - grand_total
        else:
            received, change = Decimal("0"), Decimal("0")
        legacy_id = 1 if any(row["product"].tipo_venda == "PESO" for row in resolved) else 2
        legacy_product = get_object_or_404(Produto, pk=legacy_id)
        if open_sale_id:
            sale = Venda.objects.select_for_update().filter(pk=open_sale_id, status="ABERTA").first()
            if not sale:
                raise ValueError("A venda aberta não está mais disponível.")
            ItemVenda.objects.filter(venda_id=sale.pk).delete()
            sale.cliente_id = customer.pk if customer else None
            sale.produto_id = legacy_product.pk
            sale.valor = grand_total
            sale.valor_total = grand_total
            sale.status = "FINALIZADA"
            sale.fidelidade = fidelity
            sale.metodo_pagamento = payment
            sale.valor_recebido = received
            sale.troco = change
            sale.codigo_promocional = promo_code or None
            sale.valor_desconto_promocional = promo_discount
            sale.valor_desconto_fidelidade = discount
            if order_data:
                sale.tipo_pedido = order_data["tipo_pedido"]
                sale.endereco_entrega = order_data.get("endereco_entrega")
                sale.nome_cliente_pedido = order_data["nome"]
                sale.telefone_cliente_pedido = order_data["telefone"]
                sale.cpf_cliente_pedido = order_data.get("cpf")
            sale.save()
        else:
            sale = Venda.objects.create(
                cliente_id=customer.pk if customer else None,
                produto_id=legacy_product.pk,
                valor=grand_total,
                valor_total=grand_total,
                status="FINALIZADA",
                fidelidade=fidelity,
                metodo_pagamento=payment,
                valor_recebido=received,
                troco=change,
                tipo_pedido=(order_data or {}).get("tipo_pedido", "RETIRADA"),
                endereco_entrega=(order_data or {}).get("endereco_entrega"),
                nome_cliente_pedido=(order_data or {}).get("nome"),
                telefone_cliente_pedido=(order_data or {}).get("telefone"),
                cpf_cliente_pedido=(order_data or {}).get("cpf"),
                codigo_promocional=promo_code or None,
                valor_desconto_promocional=promo_discount,
                valor_desconto_fidelidade=discount,
                origem_pedido="MEUPEDIDO" if online else "SISTEMA",
                status_pedido="AGUARDANDO_PRODUCAO" if online else None,
            )
        for row in resolved:
            product = row["product"]
            ItemVenda.objects.create(
                venda_id=sale.pk,
                produto_venda_id=product.pk,
                quantidade=row["quantity"],
                peso=row["weight"],
                valor_unitario=row["unit_price"],
                valor_total=row["total"],
            )
            factor = row["weight"] if product.tipo_venda == "PESO" else row["quantity"]
            for association in ProdutoVendaEstoque.objects.filter(produto_venda_id=product.pk):
                required = association.quantidade_consumida * factor
                stock = EstoqueProduto.objects.select_for_update().filter(
                    pk=association.produto_estoque_id, status="ATIVO"
                ).first()
                if not stock or Decimal(stock.quantidade) < required:
                    raise ValueError(f"Estoque insuficiente para {stock.nome if stock else 'produto associado'}.")
                remaining = Decimal(stock.quantidade) - required
                stock.quantidade = int(remaining.to_integral_value(rounding=ROUND_HALF_UP))
                stock.save(update_fields=["quantidade"])
        if fidelity and customer and points_eligible > 0 and not redeem:
            accrued = points_eligible if config and config.tipo_fidelidade == "VALOR" else Decimal("1")
            Cliente.objects.filter(pk=customer.pk).update(
                pontos_fidelidade=F("pontos_fidelidade") + accrued
            )
        if promotion:
            CodigoPromocional.objects.filter(pk=promotion.pk).update(usos=F("usos") + 1)
        if online:
            sale.numero_pedido = f"PED-{sale.pk:06d}"
            sale.save(update_fields=["numero_pedido"])
        return sale


@module_required("venda")
def vendas(request):
    return render(request, "restaurante/vendas.html", {
        "products": ProdutoVenda.objects.filter(status="ATIVO").order_by("nome"),
        "customers": Cliente.objects.filter(status="ATIVO"),
        "comandas": Comanda.objects.filter(status="ATIVO"),
        "open_sales": Venda.objects.filter(status="ABERTA").select_related("comanda").prefetch_related("itens_venda__produto_venda"),
    })


@module_required("venda")
@require_POST
def abrir_comanda(request):
    try:
        items = parse_items(request.POST.get("itens_json"))
        resolved, total = validate_items(items)
        comanda_id = int(request.POST.get("comanda_id", ""))
        with transaction.atomic():
            comanda = Comanda.objects.select_for_update().get(pk=comanda_id, status="ATIVO")
            if Venda.objects.filter(comanda_id=comanda.pk, status="ABERTA").exists():
                raise ValueError("Esta comanda já possui um pedido aberto.")
            legacy = get_object_or_404(Produto, pk=1 if any(
                item["product"].tipo_venda == "PESO" for item in resolved
            ) else 2)
            sale = Venda.objects.create(
                comanda_id=comanda.pk, produto_id=legacy.pk, valor=total,
                valor_total=total, status="ABERTA", tipo_pedido="RETIRADA",
            )
            for row in resolved:
                ItemVenda.objects.create(
                    venda_id=sale.pk, produto_venda_id=row["product"].pk,
                    quantidade=row["quantity"], peso=row["weight"],
                    valor_unitario=row["unit_price"], valor_total=row["total"],
                )
        messages.success(request, f"Pedido aberto #{sale.pk}.")
    except (ValueError, Comanda.DoesNotExist) as exc:
        messages.error(request, str(exc) or "Comanda inválida.")
    return redirect("vendas")


@module_required("venda")
@require_POST
def salvar_venda_aberta(request):
    try:
        items = parse_items(request.POST.get("itens_json"))
        resolved, total = validate_items(items)
        sale_id = int(request.POST.get("venda_aberta_id", ""))
        legacy = get_object_or_404(
            Produto,
            pk=1 if any(row["product"].tipo_venda == "PESO" for row in resolved) else 2,
        )
        with transaction.atomic():
            sale = Venda.objects.select_for_update().filter(
                pk=sale_id, status="ABERTA"
            ).first()
            if not sale:
                raise ValueError("A venda aberta não está mais disponível.")
            ItemVenda.objects.filter(venda_id=sale.pk).delete()
            sale.produto_id = legacy.pk
            sale.valor = total
            sale.valor_total = total
            sale.save(update_fields=["produto", "valor", "valor_total"])
            for row in resolved:
                ItemVenda.objects.create(
                    venda_id=sale.pk,
                    produto_venda_id=row["product"].pk,
                    quantidade=row["quantity"],
                    peso=row["weight"],
                    valor_unitario=row["unit_price"],
                    valor_total=row["total"],
                )
        messages.success(request, f"Pedido #{sale.pk} atualizado e mantido em aberto.")
    except (ValueError, TypeError) as exc:
        messages.error(request, str(exc))
    return redirect("vendas")


@module_required("venda")
@require_POST
def finalizar_venda(request):
    try:
        items = parse_items(request.POST.get("itens_json"))
        customer_id = request.POST.get("cliente_id") or None
        received = decimal_value(request.POST.get("valor_recebido", "0"), "valor recebido", Decimal("0"))
        payment = request.POST.get("metodo_pagamento", "").upper()
        if payment not in {"DINHEIRO", "CARTAO", "PIX"}:
            raise ValueError("Selecione um método de pagamento válido.")
        sale = create_sale(
            items, customer_id=customer_id, fidelity="fidelidade" in request.POST,
            redeem=request.POST.get("resgatar_fidelidade") == "1",
            payment=payment, received=received,
            open_sale_id=request.POST.get("venda_aberta_id") or None,
            promo_code=request.POST.get("codigo_promocional"),
        )
        messages.success(request, f"Venda registrada com sucesso. Pedido #{sale.pk}.")
        return redirect("imprimir_venda", pk=sale.pk)
    except (ValueError, TypeError, Produto.DoesNotExist) as exc:
        messages.error(request, str(exc) or "Não foi possível concluir a venda.")
        return redirect("vendas")


@module_required("venda")
def imprimir_venda(request, pk):
    sale = get_object_or_404(
        Venda.objects.select_related("cliente").prefetch_related("itens_venda__produto_venda"),
        pk=pk,
    )
    return render(request, "restaurante/recibo.html", {"sale": sale})


@module_required("venda")
def relatorio(request):
    sales = Venda.objects.filter(status="FINALIZADA").select_related("cliente", "produto")
    start = request.GET.get("data_inicio", "")
    end = request.GET.get("data_fim", "")
    customer_id = request.GET.get("cliente_id", "")
    if start:
        sales = sales.filter(data_venda__date__gte=start)
    if end:
        sales = sales.filter(data_venda__date__lte=end)
    if customer_id.isdigit():
        sales = sales.filter(cliente_id=customer_id)
    return render(request, "restaurante/relatorio.html", {
        "sales": sales[:500],
        "customers": Cliente.objects.all(),
        "filters": {"data_inicio": start, "data_fim": end, "cliente_id": customer_id},
        "total": sales.aggregate(value=Sum("valor"))["value"] or Decimal("0"),
        "count": sales.count(),
    })


@module_required("venda")
def exportar_csv(request):
    sales = Venda.objects.filter(status="FINALIZADA").select_related("cliente", "produto")
    start, end = request.GET.get("data_inicio"), request.GET.get("data_fim")
    if start:
        sales = sales.filter(data_venda__date__gte=start)
    if end:
        sales = sales.filter(data_venda__date__lte=end)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="relatorio_vendas.csv"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Pedido", "Data", "Cliente", "Produto", "Valor", "Pagamento"])
    for sale in sales[:5000]:
        writer.writerow([
            sale.numero_pedido or sale.pk, sale.data_venda,
            sale.cliente.nome if sale.cliente else "",
            sale.produto.nome if sale.produto else "",
            sale.valor, sale.metodo_pagamento or "",
        ])
    return response


@module_required("pedido")
def pedidos(request):
    orders = Venda.objects.filter(
        status="FINALIZADA", origem_pedido="MEUPEDIDO"
    ).order_by("-data_venda")
    return render(request, "restaurante/pedidos.html", {
        "orders": orders[:300],
        "order_statuses": [
            ("AGUARDANDO_PRODUCAO", "Aguardando produção"),
            ("EM_PRODUCAO", "Em produção"),
            ("EM_ENTREGA", "Em entrega"),
            ("FINALIZADO", "Finalizado"),
        ],
    })


@module_required("pedido")
@require_POST
def atualizar_pedido(request):
    order_id = request.POST.get("pedido_id")
    status = request.POST.get("status_pedido", "").upper()
    if status not in {"AGUARDANDO_PRODUCAO", "EM_PRODUCAO", "EM_ENTREGA", "FINALIZADO"}:
        messages.error(request, "Status de pedido inválido.")
    else:
        changed = Venda.objects.filter(
            pk=order_id, origem_pedido="MEUPEDIDO"
        ).update(status_pedido=status)
        messages.success(request, "Status atualizado.") if changed else messages.error(request, "Pedido não encontrado.")
    return redirect("pedidos")


@module_required("pagseguro")
@require_http_methods(["GET", "POST"])
def pagamentos(request):
    config = PagSeguroConfig.objects.filter(pk=1).first()
    if request.method == "POST":
        provider = request.POST.get("integrador", "PAGSEGURO").upper()
        environment = request.POST.get("ambiente", "SANDBOX").upper()
        if provider not in {"PAGSEGURO", "PAGARME", "ASAAS"} or environment not in {"SANDBOX", "PRODUCAO"}:
            messages.error(request, "Integrador ou ambiente inválido.")
        else:
            config = config or PagSeguroConfig(pk=1)
            config.integrador = provider
            config.ambiente = environment
            config.token = request.POST.get("token", "").strip()
            config.public_key = request.POST.get("public_key", "").strip()
            config.pagarme_token = request.POST.get("pagarme_token", "").strip()
            config.pagarme_public_key = request.POST.get("pagarme_public_key", "").strip()
            config.asaas_api_key = request.POST.get("asaas_api_key", "").strip()
            config.webhook_url = request.POST.get("webhook_url", "").strip() or None
            config.ativo = "ativo" in request.POST
            config.save()
            messages.success(request, "Configuração de pagamentos salva.")
            return redirect("pagamentos")
    return render(request, "restaurante/pagamentos.html", {"config": config})


@module_required("usuario")
def usuarios(request):
    records = Usuario.objects.annotate(
        total_permissoes=Count("permissoes", filter=Q(permissoes__permitido=True))
    )
    return render(request, "restaurante/usuarios.html", {"users": records})


@module_required("usuario")
@require_http_methods(["GET", "POST"])
def usuario_novo(request):
    if request.method == "POST":
        name = request.POST.get("nome", "").strip()
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("senha", "")
        full_access = "acesso_total" in request.POST
        permissions = [value for value in request.POST.getlist("modulos") if value in MODULES]
        try:
            validate_email(email)
            email_valid = True
        except ValidationError:
            email_valid = False
        if not name or len(name) > 100 or not email_valid or len(password) < 6:
            messages.error(request, "Informe nome, e-mail válido e senha com ao menos 6 caracteres.")
        elif not full_access and not permissions:
            messages.error(request, "Selecione ao menos um módulo.")
        elif Usuario.objects.filter(email=email).exists():
            messages.error(request, "Já existe um usuário cadastrado com este e-mail.")
        else:
            with transaction.atomic():
                user = Usuario.objects.create(
                    nome=name, email=email, senha=bcrypt_hash(password),
                    ativo="ativo" in request.POST, acesso_total=full_access,
                )
                if not full_access:
                    UsuarioPermissao.objects.bulk_create([
                        UsuarioPermissao(usuario_id=user.pk, modulo=module, permitido=True)
                        for module in permissions
                    ])
            messages.success(request, "Usuário cadastrado.")
            return redirect("usuarios")
    return render(request, "restaurante/usuario_form.html", {
        "title": "Novo usuário", "modules": MODULES.items(), "selected": [],
    })


@module_required("usuario")
@require_http_methods(["GET", "POST"])
def usuario_permissoes(request, pk):
    user = get_object_or_404(Usuario, pk=pk)
    if request.method == "POST":
        full_access = "acesso_total" in request.POST
        permissions = [value for value in request.POST.getlist("modulos") if value in MODULES]
        if not full_access and not permissions:
            messages.error(request, "Selecione ao menos um módulo.")
        else:
            with transaction.atomic():
                Usuario.objects.filter(pk=user.pk).update(acesso_total=full_access)
                UsuarioPermissao.objects.filter(usuario_id=user.pk).delete()
                if not full_access:
                    UsuarioPermissao.objects.bulk_create([
                        UsuarioPermissao(usuario_id=user.pk, modulo=module, permitido=True)
                        for module in permissions
                    ])
            messages.success(request, "Permissões atualizadas.")
            return redirect("usuarios")
    selected = list(UsuarioPermissao.objects.filter(
        usuario_id=user.pk, permitido=True
    ).values_list("modulo", flat=True))
    return render(request, "restaurante/usuario_form.html", {
        "title": f"Permissões: {user.nome}", "modules": MODULES.items(),
        "selected": selected, "user_record": user,
    })


@module_required("usuario")
@require_POST
def usuario_alternar(request, pk):
    user = get_object_or_404(Usuario, pk=pk)
    Usuario.objects.filter(pk=pk).update(ativo=not user.ativo)
    messages.success(request, "Status do usuário atualizado.")
    return redirect("usuarios")


@module_required("usuario")
@require_POST
def usuario_alterar_senha(request, pk):
    user = get_object_or_404(Usuario, pk=pk)
    password = request.POST.get("senha", "")
    confirmation = request.POST.get("senha_confirmacao", "")
    if len(password) < 6:
        messages.error(request, "A senha deve ter pelo menos 6 caracteres.")
    elif password != confirmation:
        messages.error(request, "A confirmação da senha não confere.")
    else:
        Usuario.objects.filter(pk=user.pk).update(
            senha=bcrypt_hash(password), tentativas_login=0, bloqueado_ate=None
        )
        messages.success(request, "Senha alterada.")
    return redirect("usuarios")


def pedido_publico(request):
    products = ProdutoVenda.objects.filter(
        status="ATIVO", vender_online=True
    ).order_by("nome")
    tracked = request.GET.get("numero", "").strip().upper()
    order = None
    if tracked:
        number = tracked if tracked.startswith("PED-") else f"PED-{tracked.zfill(6)}"
        order = Venda.objects.filter(
            numero_pedido=number, origem_pedido="MEUPEDIDO"
        ).first()
    return render(request, "restaurante/pedido_publico.html", {
        "products": products, "order": order, "tracked": tracked,
    })


@require_POST
def rastrear_pedido(request):
    number = request.POST.get("numero_pedido", "").strip()
    return redirect(f"/meupedido/?{urlencode({'numero': number})}")


@require_POST
def pedido_publico_finalizar(request):
    try:
        name = request.POST.get("nome", "").strip()
        phone = re.sub(r"[^0-9()\-\s]", "", request.POST.get("telefone", ""))
        cpf = re.sub(r"\D", "", request.POST.get("cpf", ""))
        register_customer = "cadastrar" in request.POST
        order_type = request.POST.get("tipo_pedido", "RETIRADA").upper()
        address = request.POST.get("endereco_entrega", "").strip()
        if not name or not phone:
            raise ValueError("Informe seu nome e telefone.")
        if order_type not in {"ENTREGA", "RETIRADA"}:
            raise ValueError("Selecione entrega ou retirada.")
        if order_type == "ENTREGA" and not address:
            raise ValueError("Informe o endereço para entrega.")
        if register_customer and len(cpf) != 11:
            raise ValueError("Informe um CPF válido para cadastrar-se.")
        if request.POST.get("metodo_pagamento", "DINHEIRO").upper() != "DINHEIRO":
            raise ValueError(
                "Pagamento online por cartão/PIX ainda não está habilitado nesta versão. "
                "Selecione dinheiro para pagar na retirada ou entrega."
            )
        customer = None
        if cpf:
            customer = Cliente.objects.filter(cpf=cpf).first()
        if register_customer:
            if customer:
                Cliente.objects.filter(pk=customer.pk).update(
                    nome=name, telefone=phone, status="ATIVO"
                )
                customer.nome, customer.telefone, customer.status = name, phone, "ATIVO"
            else:
                customer = Cliente.objects.create(
                    nome=name, cpf=cpf, telefone=phone, status="ATIVO"
                )
        sale = create_sale(
            parse_items(request.POST.get("itens_json")),
            customer_id=customer.pk if customer else None,
            fidelity="usar_fidelidade" in request.POST,
            redeem=request.POST.get("resgatar_fidelidade") == "1",
            payment="DINHEIRO",
            received=Decimal("0"),
            order_data={
                "tipo_pedido": order_type, "endereco_entrega": address,
                "nome": name, "telefone": phone, "cpf": cpf or None,
            },
            online=True,
            promo_code=request.POST.get("codigo_promocional"),
        )
        messages.success(
            request, f"Pedido realizado. Número: PED-{sale.pk:06d}. Pague em dinheiro ao receber/retirar."
        )
        return redirect(f"/meupedido/?{urlencode({'numero': f'PED-{sale.pk:06d}'})}")
    except (ValueError, TypeError) as exc:
        messages.error(request, str(exc))
        return redirect("pedido_publico")

