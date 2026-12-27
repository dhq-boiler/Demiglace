"""C06: configuration and ordered layer identity across Docker stores."""
import hashlib
import io
import json
import tarfile
import unittest
from unittest.mock import patch

from handoff_peer_test import runtime_config


class RuntimeIdentity(unittest.TestCase):
    def setUp(self):
        self.layers=["sha256:"+"1"*64,"sha256:"+"2"*64]
        self.files={}
        self.config=self.add({"rootfs":{"diff_ids":self.layers}})
        self.manifest=self.add({"config":{"digest":"sha256:"+self.config}})
        self.image=dict(Id="sha256:"+self.manifest,RootFS=dict(Layers=self.layers),
                        Descriptor=dict(mediaType="application/vnd.oci.image.manifest.v1+json",
                                        digest="sha256:"+self.manifest))

    def add(self, value):
        data=json.dumps(value).encode()
        digest=hashlib.sha256(data).hexdigest()
        self.files[digest]=data
        return digest

    def inspect(self):
        def save(command, *, stdout, **kwargs):
            with tarfile.open(fileobj=stdout,mode="w") as archive:
                for digest,data in self.files.items():
                    info=tarfile.TarInfo("blobs/sha256/"+digest)
                    info.size=len(data)
                    archive.addfile(info,io.BytesIO(data))
        with patch("handoff_peer_test.sp.run",side_effect=save):
            return runtime_config("local","fixture",self.image)

    def test_oci_and_classic_identify_same_configuration(self):
        classic=dict(Id="sha256:"+self.config)
        self.assertEqual(self.inspect(),runtime_config("local","fixture",classic))

    def test_changed_metadata_rejected(self):
        for digest in (self.config,self.manifest):
            with self.subTest(digest=digest),patch.dict(self.files,{digest:b"{}"}):
                with self.assertRaisesRegex(RuntimeError,"metadata mismatch"):
                    self.inspect()

    def test_layer_order_matters(self):
        self.image["RootFS"]["Layers"]=self.layers[::-1]
        with self.assertRaisesRegex(RuntimeError,"layer mismatch"):
            self.inspect()

    def test_descriptor_must_match_image(self):
        self.image["Id"]="sha256:"+self.config
        with self.assertRaisesRegex(RuntimeError,"descriptor"):
            self.inspect()


if __name__=="__main__":
    unittest.main()
