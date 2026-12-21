# Pixelfin development

At the beginning of every Pixelfin task, tell the user exactly: "You are working on Pixelfin's `develop` branch."

Verify the current branch and preserve existing work. Normal development changes target develop only: test, commit and push develop, verify the development registry artifact and its immutable digest, then update the personal pixelfin-test deployment with that image. Keep host settings and private user data out of this public repository and build context. Use the private host runbook for the actual Compose paths and rollback.

Do not promote changes to main or publish a new stable public release without an explicit request. Development publication must never change latest, stable tags or stable releases. Audit-only, local-only, and release-only requests do not deploy.
