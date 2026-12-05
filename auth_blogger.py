"""
One-time OAuth2 setup script for Google Blogger.

Run this ONCE locally:
  python auth_blogger.py

It will:
1. Open your browser to sign in with Google
2. Save token.json to the current folder
3. Print the token.json contents — copy that into GitHub Secret BLOGGER_TOKEN
"""

import json
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/blogger"]
CLIENT_SECRETS_FILE = "client_secret.json"
TOKEN_FILE = "token.json"


def main():
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing existing token...")
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRETS_FILE):
                print(f"\nERROR: {CLIENT_SECRETS_FILE} not found!")
                print("\nTo get it:")
                print("1. Go to https://console.cloud.google.com")
                print("2. Enable 'Blogger API v3'")
                print("3. Create OAuth2 credentials (Desktop app type)")
                print(f"4. Download and save as {CLIENT_SECRETS_FILE} in this folder")
                return

            print("Opening browser for Google sign-in...")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

    print(f"\nSuccess! {TOKEN_FILE} saved.")
    print("\n" + "=" * 60)
    print("BLOGGER_TOKEN secret value (copy everything below):")
    print("=" * 60)
    with open(TOKEN_FILE) as f:
        content = f.read()
    print(content)
    print("=" * 60)
    print("\nAdd this as GitHub Secret named: BLOGGER_TOKEN")
    print("Go to: Your repo → Settings → Secrets and variables → Actions → New secret")


if __name__ == "__main__":
    main()
