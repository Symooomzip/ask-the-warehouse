import unittest

from build_sft import schema_definitions


class SchemaDefinitionsTest(unittest.TestCase):
    def test_keeps_table_definitions_without_example_rows(self):
        context = (
            "CREATE TABLE sales (id INT, amount REAL); "
            "INSERT INTO sales VALUES (1, 9); "
            "CREATE TABLE customers (id INT, name TEXT);"
        )
        result = schema_definitions(context)
        self.assertIn("CREATE TABLE sales", result)
        self.assertIn("CREATE TABLE customers", result)
        self.assertNotIn("INSERT", result)
        self.assertNotIn("VALUES", result)


if __name__ == "__main__":
    unittest.main()
