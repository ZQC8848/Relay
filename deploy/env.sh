# Shared by the deploy scripts. Override with environment variables.
PROJECT="${QCA2A_PROJECT:-qc-async-a2a-platform}"
REGION="${QCA2A_REGION:-us-west1}"
SERVICE=hub
AR_REPO=hub
SA="hub-run@${PROJECT}.iam.gserviceaccount.com"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${AR_REPO}/hub"
ADMIN_FILE="${QCA2A_HOME:-$HOME/.config/qca2a}/admin.env"
# Discord approvals (optional). The public key is not a secret; the bot token lives in
# Secret Manager as `discord-bot-token` and is picked up by deploy.sh when it exists.
DISCORD_PUBLIC_KEY="${QCA2A_DISCORD_PUBLIC_KEY:-d5efc28f8ec2f76ff21c76949064219d69dc59a845a0f39a158415b07de06ea7}"
