MODULES = [
    ("home", "Início", "home"),
    ("estoque", "Estoque", "estoque"),
    ("comandas", "Comandas", "comanda"),
    ("clientes", "Clientes", "cliente"),
    ("produtos", "Produtos de venda", "produtovenda"),
    ("vendas", "Nova venda", "venda"),
    ("relatorio", "Relatórios", "venda"),
    ("pontos", "Pontos de fidelidade", "ponto"),
    ("fidelidade", "Config. fidelidade", "fidelidade"),
    ("pagamentos", "Pagamentos", "pagseguro"),
    ("pedidos", "Acompanhar pedidos", "pedido"),
    ("usuarios", "Usuários", "usuario"),
]


def navigation(request):
    permissions = request.session.get("user_permissions", [])
    full_access = request.session.get("user_access_total", False)
    return {
        "current_user_name": request.session.get("user_name", ""),
        "allowed_modules": {
            module for module in permissions
        } if not full_access else {entry[2] for entry in MODULES},
        "menu_modules": MODULES,
    }
