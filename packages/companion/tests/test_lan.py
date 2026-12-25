import unittest
import threading
from twp_companion import lan, model, runtime
from test_revisions import descriptor
from types import SimpleNamespace
from unittest.mock import patch


class LanTests(unittest.TestCase):
    def test_only_private_interface(self):
        for addr in ("127.0.0.1","0.0.0.0","8.8.8.8","::1","example.invalid"):
            with self.assertRaises(runtime.RuntimeFailure):
                lan.private_address(addr)
        self.assertEqual(lan.private_address("192.168.1.23"),"192.168.1.23")

    def test_local_identity_review(self):
        p={"uuid":"12345678-1234-1234-1234-123456789012","name":"Example"}
        self.assertEqual(lan.whitelist({"schemaVersion":1,"players":[p]}),[p])
        with self.assertRaises(model.InvalidData):
            lan.whitelist({"schemaVersion":1,"players":[p,p]})
        with self.assertRaises(model.InvalidData):
            lan.whitelist({"schemaVersion":1,"players":[]})

    def test_bridge_never_accepts_offline_auth(self):
        bridge=SimpleNamespace(enabled=True,geyser_id="geyser",floodgate_id="floodgate")
        rev=SimpleNamespace(descriptor=SimpleNamespace(crossplay=bridge),
                            policy=SimpleNamespace(plugins=SimpleNamespace(entries=[])))
        opts=lan.LanOptions("192.168.1.10")
        config={"java":{"auth-type":"offline"},"bedrock":{"port":19132,"clone-remote-port":False}}
        with self.assertRaises(model.InvalidData):
            lan.bridge_config(rev,config,opts)
        config["java"]["auth-type"]="floodgate"
        self.assertEqual(lan.bridge_config(rev,config,opts),config)
        rev.policy.plugins.entries=[SimpleNamespace(plugin_id="floodgate")]
        with self.assertRaises(model.InvalidData):
            lan.bridge_config(rev,config,opts)

    def test_lan_ports_and_no_public_binding(self):
        with patch.object(runtime,"docker_command",return_value=["docker","--network","none","--workdir","/instance","java","-jar","server.jar"]):
            args=lan.command("/tmp/stage","twp-paper-"+"0"*32,None,21,lan.LanOptions("10.0.0.2"),True)
        self.assertIn("10.0.0.2:25565:25565/tcp",args)
        self.assertIn("10.0.0.2:19132:19132/udp",args)
        self.assertIn("10.0.0.2:19132:19132/tcp",args)
        self.assertNotIn("--privileged",args)


    def test_opt_in_presence_and_clean_handoff(self):
        from twp_companion import revisions
        from test_revisions import policy_raw
        desc=descriptor()
        rev=revisions.Revision(desc,revisions.Policy.parse(policy_raw(),desc),None,())
        for share in (False,True):
            announced=threading.Event()
            cleared=threading.Event()
            requests=[]
            mid=rev.manifest_id
            class Client:
                def head(self,world):return mid
                def acquire(self,world):return {"runtimeEpoch":2,"hostToken":"fixture"}
                def path(self,world):return "/paper/test"
                def _request(self,method,path,*,value):
                    requests.append((path,value))
                    if path.endswith("/renew"):return {"phase":"host-starting","runtimeEpoch":2}
                    if path.endswith("/lan"):
                        (announced if value["endpoint"] else cleared).set()
                    return {}
                def push(self,*args,**kwargs):return {"manifestId":"b"*64,"uploadedBytes":0}
            class Store:
                world_id=desc.world_id
                def get(self,manifest):return rev
                def capture(self,*args,**kwargs):return {"manifestId":"b"*64}
            def fake_run(*args,**kwargs):
                kwargs["on_ready"]()
                if share:
                    self.assertTrue(announced.wait(6))
                kwargs["on_stopping"]()
                return {}
            with patch.object(lan,"run",side_effect=fake_run):
                value=lan.handoff(Client(),Store(),mid,"unused",set(),rev.policy.digest,
                    SimpleNamespace(validate=lambda:None),lan.LanOptions("192.168.10.2"),
                    [],None,revision_id="rev-next",review_after_stop=lambda:True,
                    accepted_eula=True,reviewed_image=True,reviewed_lan=True,share_lan=share)
            self.assertTrue(value["handoffPublished"])
            self.assertTrue(value["leaseReleaseConfirmed"])
            self.assertEqual(announced.is_set(),share)
            self.assertEqual(cleared.is_set(),share)
            self.assertEqual(requests[-1][0],"/paper/test/release")


if __name__=="__main__":
    unittest.main()
