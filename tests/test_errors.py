from __future__ import annotations

import unittest

from src.core.errors import ERROR_EXIT_CODE, to_exit_code


class ErrorExitCodeTests(unittest.TestCase):
    def test_defined_codes_map_to_expected_values(self) -> None:
        for code, expected in ERROR_EXIT_CODE.items():
            with self.subTest(code=code):
                self.assertEqual(to_exit_code(code), expected)

    def test_e503_grub_config_failure_maps_to_503(self) -> None:
        self.assertEqual(to_exit_code("E503"), 503)

    def test_unknown_code_falls_back_to_one(self) -> None:
        self.assertEqual(to_exit_code("E999-unknown"), 1)


if __name__ == "__main__":
    unittest.main()
