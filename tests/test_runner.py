import subprocess
import sys

def test_short_error_and_optional_traceback(tmp_path):
    exercise = tmp_path / "broken_exercise.py"
    exercise.write_text("raise ValueError('local probe')\n")
    short = subprocess.run([sys.executable, "-m", "lab", str(exercise)], capture_output=True, text=True, timeout=30)
    assert short.returncode == 1
    assert short.stderr.strip() == "broken_exercise.py:1  ValueError: local probe"
    full = subprocess.run([sys.executable, "-m", "lab", "--traceback", str(exercise)], capture_output=True, text=True, timeout=30)
    assert full.returncode == 1
    assert "Traceback (most recent call last)" in full.stderr
    assert "ValueError: local probe" in full.stderr

def test_syntax_error_location(tmp_path):
    exercise = tmp_path / "syntax_probe.py"
    exercise.write_text("def broken(:\n")
    result = subprocess.run([sys.executable, "-m", "lab", str(exercise)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert result.stderr.startswith("syntax_probe.py:1  SyntaxError:")
    assert "Traceback" not in result.stderr
