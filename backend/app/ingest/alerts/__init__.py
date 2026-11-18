"""Job alert emails: the boards that only reach you by email (LinkedIn, Glassdoor, BrighterMonday...).

- `mailbox`: reads new messages from one IMAP label (read-only; nothing is marked or moved).
- `parsers`: one per sender, each turning an alert into postings (title, company, location, link).
- `page`: the full description from a posting page, for boards whose terms allow fetching it.
- `source`: the `alerts` adapter that ties them together and remembers what it has read.
"""
