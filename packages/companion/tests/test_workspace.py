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


    def test_comparison_counts_and_reuse(self):
        from twp_companion import revisions
        from test_revisions import descriptor,policy_raw
        desc=descriptor()
        policy=revisions.Policy.parse(policy_raw(),desc)
        old_file=revisions.File("world/level.dat",5,"a"*64,("a"*64,))
        new_file=revisions.File("world/level.dat",5,"b"*64,("b"*64,))
        plugin=revisions.File("plugins/Core/config.yml",4,"c"*64,("c"*64,))
        before=revisions.Revision(desc,policy,None,(old_file,plugin))
        after=revisions.Revision(desc,policy,None,(new_file,plugin))
        result=workspace.compare(before,after)
        self.assertEqual(result["changes"]["modified"]["files"],1)
        self.assertEqual(result["changes"]["unchanged"]["files"],1)
        self.assertEqual(result["reusableObjectBytes"],4)
        self.assertEqual(result["newObjectBytes"],5)
        self.assertEqual(result["categories"]["world"]["modified"],1)


    def test_lan_hint_rejects_stale_epoch_and_public_gateway(self):
        row={"worldId":"world-1","phase":"host-starting","runtimeEpoch":3,"internetGateway":False,
             "lan":{"runtimeEpoch":3,"expiresMs":2000000000000,
                    "endpoint":{"address":"192.168.10.2","javaPort":25565,"bedrockPort":19132}}}
        client=SimpleNamespace(lan_status=lambda world:row)
        self.assertEqual(workspace.lan_status(client,"world-1")["lan"]["endpoint"]["javaPort"],25565)
        row["lan"]["runtimeEpoch"]=2
        with self.assertRaises(model.InvalidData):
            workspace.lan_status(client,"world-1")
        row["lan"]=None
        self.assertIsNone(workspace.lan_status(client,"world-1")["lan"])
        row["internetGateway"]=True
        with self.assertRaises(model.InvalidData):
            workspace.lan_status(client,"world-1")


if __name__=="__main__":
    unittest.main()
