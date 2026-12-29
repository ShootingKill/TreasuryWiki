Google Drive sync
=================

Set up Google Drive
-------------------

Drive sync is optional and manual. It transfers the complete wiki, including attachments and revisions. Use a private Google account and keep a separate backup.

1. In Google Cloud, enable the Google Drive API. Configure OAuth consent. If the project is in testing, add your Google account as a test user.
2. Create a Desktop app OAuth client. Download its JSON file. On Windows, open the folder ``%USERPROFILE%`` and save the file there as ``wiki-drive-client.json``. Keep it outside your wiki, source tree and synced folders.
3. Make sure Windows Credential Manager is available. The app needs an unlocked system keyring and has no plaintext fallback.
4. Save your wiki. Choose Sync > Sync / retry, read the confirmation and authorize the intended account in your browser within two minutes.

The app uses the hidden application data area of Drive. You will not see the snapshots in My Drive. You do not need the Drive desktop client.

Use a second computer
---------------------

1. Complete a successful sync on the first computer and close the wiki.
2. Securely copy the saved original .wiki file to a separate local folder on the second computer. Do not create a wiki with the same name or use Import backup or Recovery copy. Those create different identities.
3. Configure the same desktop OAuth client on the second computer. Open the copied file with the same password and authorize the same Google account.
4. Sync before editing and again after saving. Avoid editing on both computers at once.

Do not combine direct Drive sync with external folder sync. The wiki cannot verify an external service's status. If you see possible conflict copies, preserve and inspect each file separately.

Check sync status and retry
---------------------------

Saved means your changes are local. Pending means changes have not been verified on Drive. Neither Ctrl+S nor autosave uploads them. Choose Sync > Sync / retry when you have a connection.

Wait for verification before switching devices. Sync status describes the last check, not a live connection. A newer remote version can include moved or deleted pages.

If sync fails, keep the local file. Check the connection, account, available storage and password. Wait for quota limits to reset if necessary. Retry instead of deleting application data. An interrupted request may already have created a snapshot.

Resolve a sync conflict
-----------------------

The conflict comparison covers whole wikis. Keep selects one complete version, not a single page. There is no automatic merge.

1. Compare the text, revisions, page locations, tags, research records and attachment details.
2. If you need changes from both versions, cancel first. Save an independent Recovery copy of your local edits and preserve any other device's copy.
3. Retry sync and keep the version you want as the starting point. Manually transfer the missing edits from your saved copy. Save and sync again.

Older snapshots can remain on Drive but there is no in-app snapshot browser. Do not rely on sync as your only backup.

Disconnect or change protection
-------------------------------

Sync > Disconnect Drive forgets the locally saved token for all wikis on this operating-system account. It does not remove local content, the client JSON or remote snapshots. To revoke access, remove the connection in your Google account too. If authorization expires, disconnect and sign in again.

Each changed version uploads a full snapshot. Old snapshots, including deleted content, consume storage and are not automatically pruned. An unencrypted wiki uploads unencrypted contents. Drive can see identifiers, sizes, checksums, times and relationships between versions.

Wiki > Encryption starts a new sync identity. It does not rewrite earlier uploads. After changing protection, sync the updated file and repeat the second-computer setup with that file.
