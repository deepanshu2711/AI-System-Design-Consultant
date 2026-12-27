import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.agents.api_designer import UPLOAD_ENDPOINT, api_designer_agent, build_api
from app.schema.api import ApiInputs
from app.schema.database import DatabaseDesign
from app.schema.review import ReviewFeedback, ReviewIssues

DATABASE = DatabaseDesign.model_construct(tables=[], relationships=[])


def make_inputs(*endpoints: tuple[str, str]) -> ApiInputs:
    return ApiInputs(
        reasoning="Simple API.",
        needs_realtime=False,
        confidence="high",
        endpoints=[
            {
                "description": "Does something",
                "action": action,
                "path": path,
                "source_table": "none",
                "access": "logged in",
                "input_fields": ["text"],
                "output_fields": ["id"],
            }
            for action, path in endpoints
        ],
    )


def paths(design) -> list[str]:
    return [f"{e.method} {e.path}" for e in design.endpoints]


class UploadEndpointTests(unittest.TestCase):
    def test_media_product_gets_upload_endpoint(self):
        design = build_api(make_inputs(("create", "/messages")), DATABASE, has_media=True)

        self.assertEqual(paths(design), ["POST /api/v1/messages", "POST /api/v1/uploads"])
        self.assertTrue(design.endpoints[-1].requires_auth)
        self.assertIn("upload_url", design.endpoints[-1].responses[0].example_body)

    def test_product_without_media_does_not_get_one(self):
        design = build_api(make_inputs(("create", "/messages")), DATABASE, has_media=False)

        self.assertEqual(paths(design), ["POST /api/v1/messages"])

    def test_keeps_the_upload_endpoint_the_model_chose(self):
        design = build_api(make_inputs(("create", "/files/upload")), DATABASE, has_media=True)

        self.assertEqual(paths(design), ["POST /api/v1/files/upload"])

    def test_reading_uploads_does_not_count_as_uploading(self):
        design = build_api(make_inputs(("list", "/uploads")), DATABASE, has_media=True)

        self.assertEqual(paths(design), ["GET /api/v1/uploads", "POST /api/v1/uploads"])

    def test_review_round_hides_it_from_the_model_and_keeps_it_in_the_design(self):
        inputs = make_inputs(*[("create", f"/things{i}") for i in range(10)])
        previous = build_api(inputs, DATABASE, has_media=True)
        self.assertIn(UPLOAD_ENDPOINT, previous.endpoints)
        state = {
            "clarified_requirements": SimpleNamespace(involves_media_content=True),
            "database_design": DATABASE,
            "api_design": previous,
            "review_feedback": ReviewFeedback(
                approved=False,
                summary="1 to fix",
                issues=[ReviewIssues(
                    target="api_designer_agent", severity="blocker",
                    description="No endpoint supports: search.", suggested_fix="Add one.")],
            ),
        }

        with patch("app.agents.api_designer.invoke_structured",
                   AsyncMock(return_value=inputs)) as model:
            command = asyncio.run(api_designer_agent(state))

        sent = "\n".join(str(m.content) for m in model.call_args.args[2])
        self.assertIn("/api/v1/things9", sent)
        self.assertNotIn("/api/v1/uploads", sent)
        self.assertIn(UPLOAD_ENDPOINT, command.update["api_design"].endpoints)


if __name__ == "__main__":
    unittest.main()
