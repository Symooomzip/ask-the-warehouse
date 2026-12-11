import unittest

from prepare import execute_reference


CONTEXT = "CREATE TABLE sales (amount INTEGER); INSERT INTO sales VALUES (3), (5);"


class PrepareTest(unittest.TestCase):
    def test_read_query_is_kept(self):
        self.assertEqual(execute_reference(CONTEXT, "SELECT SUM(amount) FROM sales"), ("ok", 1))

    def test_write_is_rejected(self):
        self.assertEqual(execute_reference(CONTEXT, "DELETE FROM sales"), ("not_select", 0))
        self.assertEqual(execute_reference(CONTEXT, "WITH x AS (SELECT 1) DELETE FROM sales"),
                         ("sql_error", 0))

    def test_context_cannot_attach_a_host_file(self):
        context = "CREATE TABLE sales (amount INTEGER); ATTACH DATABASE 'outside.db' AS other;"
        self.assertEqual(execute_reference(context, "SELECT * FROM sales"),
                         ("context_error", 0))

    def test_empty_result_is_excluded(self):
        self.assertEqual(execute_reference(CONTEXT, "SELECT * FROM sales WHERE amount > 9"),
                         ("empty", 0))

    def test_many_rows_are_excluded(self):
        context = "CREATE TABLE sales (amount INTEGER);" + "".join(
            f"INSERT INTO sales VALUES ({n});" for n in range(101)
        )
        self.assertEqual(execute_reference(context, "SELECT amount FROM sales"),
                         ("too_many_rows", 101))


if __name__ == "__main__":
    unittest.main()
