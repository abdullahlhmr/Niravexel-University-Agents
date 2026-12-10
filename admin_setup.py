"""Set/reset the local admin password interactively; never store plaintext."""
from getpass import getpass
from core.admin_auth import configure

if __name__ == '__main__':
    password = getpass('New admin password (at least 12 characters): ')
    if password != getpass('Repeat password: '):
        raise SystemExit('Passwords do not match. Nothing changed.')
    configure(password)
    print('Admin password saved locally. Open /admin on your running app.')
