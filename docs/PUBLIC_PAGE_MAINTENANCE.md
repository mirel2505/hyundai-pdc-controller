# Public project page maintenance

For every significant user-visible release, update the Romanian and English README together. Describe only published and validated functionality, and keep Marketplace/install links, migration notes, limitations and support links current. The main branch is the public presentation; the tagged releases are the validated installation source. Do not merge development code just to update the page.

Use Actions → **Refresh public documentation screenshots** → Run workflow when visual changes warrant new screenshots. This workflow checks out the latest published stable release and uses its synthetic browser test fixtures, not a real Home Assistant installation. It adds screenshot checkpoints to test code in the ephemeral checkout only. The gallery is updated only after both browser tests succeed and the expected PNG files are validated. If a fixture checkpoint changes, update the capture helper; failed runs leave the existing gallery unchanged. The gallery states the actual captured release. No additional application release is created.

Never publish private home data, tokens, real entity IDs or credentials. Do not claim compatibility or performance beyond published documentation and tests.
