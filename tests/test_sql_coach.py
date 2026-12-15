import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "script"))

import unittest

from app.sql_coach import answer


class SqlCoachTests(unittest.TestCase):
    def test_ignores_python_questions(self):
        self.assertIsNone(answer("requests.get 정의 알려줘"))
        self.assertIsNone(answer("없는함수() 호출 위치"))

    def test_select_equality(self):
        result = answer("users에서 name이 홍길동인 행 조회")
        self.assertIn("SELECT *", result["example"])
        self.assertIn("FROM users", result["example"])
        self.assertIn("WHERE name = '홍길동'", result["example"])
        self.assertIn("실행하지 않습니다", result["text"])

    def test_delete_requires_where(self):
        result = answer("orders에서 id가 3인 행 삭제")
        self.assertIn("DELETE FROM orders", result["example"])
        self.assertIn("WHERE id = 3", result["example"])
        refused = answer("users 테이블 전부 삭제")
        self.assertIn("WHERE 없는 DELETE", refused["text"])
        self.assertNotIn("example", refused)

    def test_refuses_complex_sql(self):
        self.assertIn("JOIN", answer("users와 orders를 조인해서 name이 a인 행 조회")["text"])
        self.assertIn("UPDATE", answer("UPDATE users SET name = 'a'")["text"])
        self.assertIn("DROP", answer("DROP TABLE users")["text"])
        pasted = answer("DELETE FROM users WHERE id = 1; DELETE FROM orders WHERE id = 2")
        self.assertIn("하나만", pasted["text"])

    def test_filters_and_sort(self):
        result = answer("sales에서 amount가 10과 20 사이이고 status가 done인 행을 amount 내림차순으로 10건 조회")
        sql = result["example"]
        self.assertIn("BETWEEN 10 AND 20", sql)
        self.assertIn("status = 'done'", sql)
        self.assertIn("AND", sql)
        self.assertIn("ORDER BY amount DESC", sql)
        self.assertIn("LIMIT 10", sql)
        like = answer("posts에서 title이 공지로 시작하는 행 조회")
        self.assertIn("LIKE '공지%'", like["example"])
        listed = answer("orders에서 id가 1, 2, 3인 행 삭제")
        self.assertIn("IN (1, 2, 3)", listed["example"])
        empty = answer("users에서 email이 비어 있는 행 조회")
        self.assertIn("email IS NULL", empty["example"])

    def test_quotes_text_literally(self):
        result = answer("users에서 name이 ' OR '1'='1 인 행 조회")
        self.assertIn("WHERE name =", result["example"])
        self.assertNotIn("OR '1'", result["example"])

    def test_explains_pasted_select_and_grammar(self):
        result = answer("SELECT id, name FROM users WHERE age >= 20 ORDER BY name ASC LIMIT 5")
        self.assertIn("SELECT id, name", result["example"])
        self.assertIn("age >= 20", result["example"])
        grammar = answer("SQL 조회 문법 알려줘")
        self.assertIn("DELETE FROM", grammar["text"])
        self.assertIn("WHERE", grammar["text"])

    def test_keeps_korean_column_text(self):
        result = answer("accounts에서 은행코드가 001인 행 조회")
        self.assertIn('WHERE "은행코드" = \'001\'', result["example"])