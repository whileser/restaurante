from django.test import SimpleTestCase

from .models import Cliente, ItemVenda, Venda
from .views import bcrypt_hash, bcrypt_verify, parse_items


class ExistingDatabaseCompatibilityTests(SimpleTestCase):
    def test_existing_tables_are_not_managed_by_django(self):
        self.assertFalse(Cliente._meta.managed)
        self.assertFalse(Venda._meta.managed)
        self.assertFalse(ItemVenda._meta.managed)

    def test_php_bcrypt_hash_is_verified(self):
        password = "senha-local-de-teste"
        django_hash = bcrypt_hash(password)
        php_hash = "$2y$" + django_hash[4:]

        self.assertTrue(bcrypt_verify(password, php_hash))
        self.assertFalse(bcrypt_verify("senha-incorreta", php_hash))

    def test_sale_items_must_be_json_objects(self):
        self.assertEqual(parse_items('[{"produto_id": 1}]'), [{"produto_id": 1}])
        with self.assertRaises(ValueError):
            parse_items('["not-an-item"]')
