import unittest

import webview_flags


class WebviewFlagsTest(unittest.TestCase):
    def test_dedicated_gpu_not_forced_by_default(self):
        args = webview_flags.browser_args({})
        self.assertNotIn("--force-high-performance-gpu", args)
        self.assertIn("--enable-gpu-rasterization", args)

    def test_opt_in_setting_restores_flag(self):
        self.assertIn("--force-high-performance-gpu", webview_flags.browser_args({"webview_high_performance_gpu": True}))
        self.assertNotIn("--force-high-performance-gpu", webview_flags.browser_args({"webview_high_performance_gpu": "yes"}))

    def test_existing_environment_value_is_kept(self):
        env = {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--custom"}
        self.assertEqual(webview_flags.apply(env), "--custom")


if __name__ == "__main__":
    unittest.main()
