from __future__ import annotations

import unittest
import importlib
import sys
from types import ModuleType
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Session


base_module = ModuleType("app.db")


class IsolatedBase(DeclarativeBase):
    pass


base_module.Base = IsolatedBase
with patch.dict(sys.modules, {"app.db": base_module}):
    models = importlib.import_module("app.models")
Base = models.Base
ApprovalDecision = models.ApprovalDecision
sys.modules.pop("app.models", None)


class ApprovalDecisionConstraintTests(unittest.TestCase):
    def test_database_rejects_a_second_decision_for_the_same_approval(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(ApprovalDecision(approval_id="approval-1", decided_by="reviewer-1",
                                    decision="approved", note="first"))
            db.commit()
            db.add(ApprovalDecision(approval_id="approval-1", decided_by="reviewer-2",
                                    decision="rejected", note="duplicate"))
            with self.assertRaises(IntegrityError):
                db.commit()
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
