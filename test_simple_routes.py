"""TESTONLY: static routing changes only; no network or production DB."""
import unittest
import server

class SimpleRoutesTests(unittest.TestCase):
    def test_simple_home_preserves_existing_workspace_and_allowlist(self):
        routes = getattr(server, 'STATIC_ROUTES', {})
        self.assertEqual(routes.get('/'), ('simple-parser.html', 'text/html; charset=utf-8'))
        self.assertEqual(routes.get('/workspace'), ('index.html', 'text/html; charset=utf-8'))
        self.assertEqual(routes.get('/search'), ('index.html', 'text/html; charset=utf-8'))
        self.assertEqual(routes.get('/simple-parser.js'), ('simple-parser.js', 'text/javascript; charset=utf-8'))
        self.assertEqual(routes.get('/simple-parser.css'), ('simple-parser.css', 'text/css; charset=utf-8'))
        for path in ('/server.py', '/../../server.py', '/.runtime/workspace.sqlite3', '/api/execute', '/simple-parser.js?path=evil'):
            self.assertNotIn(path, routes)

if __name__ == '__main__':
    unittest.main()
