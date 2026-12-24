import unittest
from twp_companion import mobile


class TemplateTest(unittest.TestCase):
    def test_no_pass_is_invented(self):
        runtime={"minecraftVersion":"1.21.11","paperBuild":"123","geyserVersion":"fixture-1",
                 "floodgateVersion":"fixture-2","transport":"host-local"}
        versions={platform:{"osVersion":"fixture-1","gameVersion":"fixture-2"}
                  for platform in mobile.PLATFORMS}
        value=mobile.template("a"*40,runtime,versions)
        result=mobile.evaluate(value)
        self.assertEqual(len(value["records"]),8)
        self.assertEqual(len(result["pending"]),56)
        self.assertFalse(result["recordedCrossplayChecksPass"])
        self.assertFalse(result["recordedHandoffChecksPass"])
        self.assertFalse(result["independentlyVerified"])


if __name__=="__main__":
    unittest.main()
