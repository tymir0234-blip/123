# WSGI configuration for PythonAnywhere
# Copy this content to your WSGI configuration file on PythonAnywhere

import sys
import os

# Add your project directory to the sys.path
project_home = '/home/qwerty66xs/kayzee-chat/server'
if project_home not in sys.path:
    sys.path.insert(0, project_home)

# Set environment variables
os.environ['SECRET_KEY'] = 'your-super-secret-key-change-this'

from app import app as application
