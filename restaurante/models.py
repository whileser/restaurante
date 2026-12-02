from django.db import models


class ExistingTable(models.Model):
    class Meta:
        abstract = True
        managed = False


class Cliente(ExistingTable):
    nome = models.CharField(max_length=150)
    cpf = models.CharField(max_length=14, null=True, blank=True)
    telefone = models.CharField(max_length=20)
    status = models.CharField(max_length=10, default="ATIVO")
    pontos_fidelidade = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    data_cadastro = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "clientes"
        ordering = ["nome"]


class Comanda(ExistingTable):
    nome = models.CharField(max_length=100)
    codigo_barras = models.CharField(max_length=50, null=True, blank=True)
    status = models.CharField(max_length=10, default="ATIVO")
    criado_em = models.DateTimeField(null=True, blank=True)
    atualizado_em = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "comandas"
        ordering = ["nome"]


class EstoqueProduto(ExistingTable):
    nome = models.CharField(max_length=150)
    codigo_barras = models.CharField(max_length=50, null=True, blank=True)
    quantidade = models.IntegerField(default=0)
    valor_compra = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    data_validade = models.DateField()
    dias_alerta = models.IntegerField(default=5)
    status = models.CharField(max_length=10, default="ATIVO")
    data_cadastro = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "estoque_produtos"
        ordering = ["data_validade"]


class FidelidadeConfig(ExistingTable):
    compras_necessarias = models.IntegerField(default=10)
    percentual_premio = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    modelo_premio = models.CharField(max_length=30, default="PERCENTUAL")
    tipo_fidelidade = models.CharField(max_length=15, default="QUANTIDADE")
    meta_fidelidade = models.DecimalField(max_digits=10, decimal_places=2, default=10)
    beneficio = models.CharField(max_length=255, null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "fidelidade_config"


class FidelidadeResgate(ExistingTable):
    cliente = models.ForeignKey(
        Cliente, db_column="cliente_id", on_delete=models.DO_NOTHING, db_constraint=False
    )
    pontos_resgatados = models.DecimalField(max_digits=10, decimal_places=2)
    data_resgate = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "fidelidade_resgates"


class Produto(ExistingTable):
    nome = models.CharField(max_length=50)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "produtos"


class ProdutoVenda(ExistingTable):
    nome = models.CharField(max_length=150)
    descricao = models.TextField(null=True, blank=True)
    imagem = models.CharField(max_length=255, null=True, blank=True)
    codigo_barras = models.CharField(max_length=50, null=True, blank=True)
    gera_pontos = models.BooleanField(default=False)
    permite_resgate = models.BooleanField(default=False)
    vender_online = models.BooleanField(default=False)
    tipo_venda = models.CharField(max_length=10, default="UNIDADE")
    valor_venda = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=10, default="ATIVO")
    data_criacao = models.DateTimeField(null=True, blank=True)
    data_atualizacao = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "produtos_venda"
        ordering = ["nome"]


class ProdutoVendaEstoque(ExistingTable):
    produto_venda = models.ForeignKey(
        ProdutoVenda, db_column="produto_venda_id", on_delete=models.DO_NOTHING,
        db_constraint=False,
    )
    produto_estoque = models.ForeignKey(
        EstoqueProduto, db_column="produto_estoque_id", on_delete=models.DO_NOTHING,
        db_constraint=False,
    )
    quantidade_consumida = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    unidade_medida = models.CharField(max_length=30, null=True, blank=True)
    criado_em = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "produto_venda_estoque"


class Usuario(ExistingTable):
    nome = models.CharField(max_length=100)
    email = models.CharField(max_length=150)
    senha = models.CharField(max_length=255)
    tentativas_login = models.IntegerField(default=0)
    bloqueado_ate = models.DateTimeField(null=True, blank=True)
    ativo = models.BooleanField(default=True)
    acesso_total = models.BooleanField(default=True)
    criado_em = models.DateTimeField(null=True, blank=True)
    atualizado_em = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "usuarios"
        ordering = ["nome"]


class UsuarioPermissao(ExistingTable):
    usuario = models.ForeignKey(
        Usuario, db_column="usuario_id", on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="permissoes",
    )
    modulo = models.CharField(max_length=50)
    permitido = models.BooleanField(default=True)
    criado_em = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "usuario_permissoes"


class Venda(ExistingTable):
    cliente = models.ForeignKey(
        Cliente, db_column="cliente_id", null=True, blank=True, on_delete=models.DO_NOTHING,
        db_constraint=False,
    )
    comanda = models.ForeignKey(
        Comanda, db_column="comanda_id", null=True, blank=True, on_delete=models.DO_NOTHING,
        db_constraint=False,
    )
    produto = models.ForeignKey(
        Produto, db_column="produto_id", on_delete=models.DO_NOTHING, db_constraint=False
    )
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    valor_total = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status = models.CharField(max_length=12, default="FINALIZADA")
    status_pedido = models.CharField(max_length=30, null=True, blank=True)
    fidelidade = models.BooleanField(default=False)
    metodo_pagamento = models.CharField(max_length=10, null=True, blank=True)
    valor_recebido = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    troco = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tipo_pedido = models.CharField(max_length=10, default="RETIRADA")
    endereco_entrega = models.TextField(null=True, blank=True)
    nome_cliente_pedido = models.CharField(max_length=150, null=True, blank=True)
    telefone_cliente_pedido = models.CharField(max_length=20, null=True, blank=True)
    cpf_cliente_pedido = models.CharField(max_length=14, null=True, blank=True)
    codigo_promocional = models.CharField(max_length=50, null=True, blank=True)
    valor_desconto_promocional = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    valor_desconto_fidelidade = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    origem_pedido = models.CharField(max_length=20, null=True, blank=True)
    numero_pedido = models.CharField(max_length=30, null=True, blank=True)
    data_venda = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "vendas"
        ordering = ["-data_venda"]


class ItemVenda(ExistingTable):
    venda = models.ForeignKey(
        Venda, db_column="venda_id", on_delete=models.DO_NOTHING, db_constraint=False,
        related_name="itens_venda",
    )
    produto_venda = models.ForeignKey(
        ProdutoVenda, db_column="produto_venda_id", on_delete=models.DO_NOTHING,
        db_constraint=False,
    )
    quantidade = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    peso = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    valor_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    valor_total = models.DecimalField(max_digits=10, decimal_places=2)
    data_criacao = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "itens_venda"


class PagSeguroConfig(ExistingTable):
    ambiente = models.CharField(max_length=10, default="SANDBOX")
    token = models.CharField(max_length=255, default="")
    public_key = models.CharField(max_length=255, default="")
    webhook_url = models.CharField(max_length=500, null=True, blank=True)
    ativo = models.BooleanField(default=False)
    integrador = models.CharField(max_length=10, default="PAGSEGURO")
    pagarme_token = models.CharField(max_length=255, default="")
    pagarme_public_key = models.CharField(max_length=255, default="")
    asaas_api_key = models.CharField(max_length=255, default="")
    criado_em = models.DateTimeField(null=True, blank=True)
    atualizado_em = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "pagseguro_config"


class Pagamento(ExistingTable):
    venda = models.ForeignKey(
        Venda, db_column="venda_id", on_delete=models.DO_NOTHING, db_constraint=False
    )
    metodo = models.CharField(max_length=10)
    gateway_id = models.CharField(max_length=100, null=True, blank=True)
    status = models.CharField(max_length=50, default="PENDENTE")
    resposta_json = models.TextField(null=True, blank=True)
    data_criacao = models.DateTimeField(null=True, blank=True)
    data_atualizacao = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "pagamentos_pagseguro"


class CodigoPromocional(ExistingTable):
    codigo = models.CharField(max_length=50)
    tipo = models.CharField(max_length=15, default="PERCENTUAL")
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    validade = models.DateField(null=True, blank=True)
    limite_usos = models.IntegerField(default=0)
    usos = models.IntegerField(default=0)
    ativo = models.BooleanField(default=True)
    data_criacao = models.DateTimeField(null=True, blank=True)

    class Meta(ExistingTable.Meta):
        abstract = False
        db_table = "codigos_promocionais"
