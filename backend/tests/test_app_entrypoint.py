"""Both supported launch modes must serve the same application routes."""

import runpy
import unittest
from unittest.mock import patch

from fastapi.routing import APIRoute

import main


def registered_routes(app):
    return [(route.path, route.methods) for route in app.routes if isinstance(route, APIRoute)]


class EntrypointTests(unittest.TestCase):
    def test_script_registers_all_routes_before_serving(self):
        # Stop where Uvicorn would block. Letting run() return would mask late registrations.
        with patch("review_queue.set_pipeline_service"), patch("uvicorn.run", side_effect=SystemExit) as serve:
            with self.assertRaises(SystemExit):
                runpy.run_path(main.__file__, run_name="__main__")

        serve.assert_called_once()
        script_app = serve.call_args.args[0]
        self.assertEqual(registered_routes(script_app), registered_routes(main.app))
        self.assertIn("/api/retail-returns/eligibility", script_app.openapi()["paths"])
