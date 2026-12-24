import unittest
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


if __name__=="__main__":
    unittest.main()
