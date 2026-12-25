import unittest
from types import SimpleNamespace
from twp_companion import workspace, model


class WorkspaceTests(unittest.TestCase):
    def test_project_only_known_fields(self):
        rows=workspace.workspaces([{"worldId":"world-1","name":"Friends","headManifest":"a"*64,"secret":"ignored"}])
        self.assertEqual(rows,[{"worldId":"world-1","name":"Friends","headManifest":"a"*64}])
        with self.assertRaises(model.InvalidData):
            workspace.workspaces(rows+rows)
        with self.assertRaises(model.InvalidData):
            workspace.workspaces([{"worldId":"../wrong","name":"World","headManifest":None}])

    def test_history_validation(self):
        row={"manifestId":"a"*64,"parentManifest":None,"revisionId":"rev-1",
             "createdAt":"2026-12-25T10:00:00Z","fileCount":3,"logicalBytes":5}
        self.assertEqual(workspace.history([row]),[row])
        with self.assertRaises(model.InvalidData):
            workspace.history([dict(row,logicalBytes=-1)])
        with self.assertRaises(model.InvalidData):
            workspace.history([dict(row,manifestId="bad")])


    def test_recovery_is_read_only_and_distinguishes_divergence(self):
        class Store:
            world_id="world-1"
            def get(self, candidate):
                return SimpleNamespace(parent="b"*64)
            def head(self):
                return "b"*64
        for head, expected in (("a"*64,"published"),("b"*64,"parent-current"),("c"*64,"diverged")):
            client=SimpleNamespace(head=lambda world:head)
            result=workspace.recover_status(client,Store(),"a"*64)
            self.assertEqual(result["state"],expected)
            self.assertFalse(result["automaticPublish"])


if __name__=="__main__":
    unittest.main()
