"""Verify the startup wrapper forwards the ground modem's selected baud."""
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch
import subprocess

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/start-can3.py'


class StartCAN3Tests(unittest.TestCase):
    def test_selected_modem_baud_is_forwarded_to_receiver(self):
        with patch.object(sys, 'argv', [str(SCRIPT), '--port', 'COM11', '--baud', '57600', '--session', 'radio-bench']), patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(SCRIPT), run_name='__main__')
        self.assertEqual(result.exception.code, 0)
        command = run.call_args_list[1].args[0]
        self.assertEqual(command[command.index('--baud') + 1], '57600')
        self.assertEqual(command[command.index('--port') + 1], 'COM11')
        self.assertEqual(command[command.index('--session') + 1], 'radio-bench')

    def test_invalid_baud_does_not_start_services(self):
        with patch.object(sys, 'argv', [str(SCRIPT), '--port', 'COM11', '--baud', '0']), patch('subprocess.run') as run, patch('sys.stderr'):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(SCRIPT), run_name='__main__')
        self.assertEqual(result.exception.code, 2)
        run.assert_not_called()
