"""评分回归检查，覆盖硬失败、缺证、虚假证据编号和校准答案泄漏。"""
import unittest

from grade import packet, validate, verdict


class JudgeChecks(unittest.TestCase):
    def test_semantic_pass_cannot_override_browser_failure(self):
        self.assertEqual(verdict([{"status": "fail"}], [{"status": "pass"}]), "fail")

    def test_missing_evidence_is_not_success(self):
        self.assertEqual(verdict([{"status": "pass"}], [{"status": "insufficient"}]), "insufficient")

    def test_unknown_evidence_is_rejected(self):
        data = packet("验证按钮可点", ["操作成功"], {"browser": {"ok": False}})
        item = {"id": "Q1", "status": "pass", "reason": "操作成功", "refs": ["not-in-trace"]}
        with self.assertRaises(ValueError):
            validate([item], data)

    def test_calibration_labels_stay_out_of_request(self):
        data = packet("核对结果", ["符合原文"], {"M1": "用户原文"})
        self.assertEqual(set(data), {"goal", "criteria", "evidence"})
        self.assertEqual(set(data["criteria"][0]), {"id", "criterion"})
        self.assertEqual(validate([{"id": "Q1", "status": "insufficient", "reason": "无操作记录", "refs": []}], data)[0]["status"],
                         "insufficient")


if __name__ == "__main__":
    unittest.main()
