RCPL PROJECT - CLAUDE HANDOFF

CONTENTS
1. RCPL_FULL_PROJECT_BACKUP.zip
   Complete preserved project folder with original relative paths.
   SQLite database files are included as safe online snapshots.

2. CLAUDE_SOURCE_PART_XX.txt
   Readable source/configuration files grouped by relative path.
   Upload these text files to Claude for source review.

3. manifest.json
   Included file paths, SHA256 hashes, excluded files and database backup results.

SECURITY
- Original .env files are excluded.
- .env.example is retained.
- Runtime uploads, generated outputs, logs, caches and dependency folders are excluded.
- Database snapshots are included in the full backup ZIP, not in the Claude text parts.
- Never share credentials, production secrets or personal data with an AI service.

IMPORTANT
The ZIP is a complete local archive. Do not assume a normal Claude chat can
read ZIP contents directly. Extract it locally for Claude Code, or upload the
CLAUDE_SOURCE_PART text files to a Claude chat/project.
