"""PythonAnywhere entry point for the US Beginner subdomain."""
import os
from pathlib import Path
os.environ['NIRAVEXEL_PUBLIC_URL'] = 'https://' + Path.home().name + '.pythonanywhere.com'
from deploy_app import app
