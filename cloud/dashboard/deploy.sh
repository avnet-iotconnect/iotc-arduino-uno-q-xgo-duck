#!/usr/bin/env bash
# Deploys the XGO-Duck dashboard's backend (see README.md) into your own AWS
# account: an IAM role, a Lambda function, and an HTTP API in front of it. Safe
# to re-run - each step checks whether its resource already exists and updates
# it instead of failing. The page itself (dashboard.html) is published by GitHub
# Pages, not by this script.
#
# Run this on a machine where `aws` is configured with your own credentials
# (this repo/session never holds any).
#
# No /IOTCONNECT secret is needed here: this dashboard has no server-side
# solution key at all (see lambda_function.py's header comment) - each person
# who signs in supplies their own solution key/environment/login in the
# browser. This script just stands up the compute.
#
# Optional environment variables:
#   TEMPLATE_CODE    device-template code the device picker is limited to
#                    (default xgoduck, set to "" to list every device)
#   AWS_REGION       default us-east-1
#   FUNCTION_NAME    default xgoduck-dashboard-api
#   ROLE_NAME        default xgoduck-dashboard-lambda
#   API_NAME         default xgoduck-dashboard
#   PAGE_URL         where the API's / redirects (default: this repo's GitHub Pages)
#
# Usage:
#   ./deploy.sh

set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

TEMPLATE_CODE="${TEMPLATE_CODE-xgoduck}"
AWS_REGION="${AWS_REGION:-us-east-1}"
FUNCTION_NAME="${FUNCTION_NAME:-xgoduck-dashboard-api}"
ROLE_NAME="${ROLE_NAME:-xgoduck-dashboard-lambda}"
API_NAME="${API_NAME:-xgoduck-dashboard}"
PAGE_URL="${PAGE_URL:-https://avnet-iotconnect.github.io/iotc-arduino-uno-q-xgo-duck/}"

command -v aws >/dev/null || { echo "aws CLI not found - install/configure it first" >&2; exit 1; }
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "Deploying to account $ACCOUNT_ID, region $AWS_REGION"

# --- 1. IAM role -----------------------------------------------------------
echo "== IAM role: $ROLE_NAME"
TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  echo "  role already exists"
else
  aws iam create-role --role-name "$ROLE_NAME" --assume-role-policy-document "$TRUST" >/dev/null
  echo "  created role"
fi
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole >/dev/null
ROLE_ARN=$(aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)

# --- 2. package --------------------------------------------------------
echo "== packaging"
TMPZIP=$(mktemp -u /tmp/xgoduck-dashboard-XXXXXX.zip)
zip -j "$TMPZIP" lambda_function.py iotc_client.py >/dev/null
echo "  $TMPZIP ($(du -h "$TMPZIP" | cut -f1))"

# --- 3. Lambda -----------------------------------------------------------
echo "== Lambda: $FUNCTION_NAME"
ENV_JSON=$(python3 -c "
import json
env = {}
env['TEMPLATE_CODE'] = '$TEMPLATE_CODE'
env['PAGE_URL'] = '$PAGE_URL'
print(json.dumps({'Variables': env}))
")
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$AWS_REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION_NAME" --region "$AWS_REGION" \
    --zip-file "fileb://$TMPZIP" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$AWS_REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION_NAME" --region "$AWS_REGION" \
    --environment "$ENV_JSON" >/dev/null
  echo "  updated existing function"
else
  # A role just created can take a few seconds to become assumable.
  for i in $(seq 1 10); do
    if aws lambda create-function --function-name "$FUNCTION_NAME" --region "$AWS_REGION" \
        --runtime python3.12 --handler lambda_function.lambda_handler --role "$ROLE_ARN" \
        --timeout 30 --memory-size 256 --zip-file "fileb://$TMPZIP" \
        --environment "$ENV_JSON" >/dev/null 2>/tmp/xgoduck-dashboard-create.err; then
      echo "  created function"
      break
    fi
    if grep -q "cannot be assumed" /tmp/xgoduck-dashboard-create.err && [ "$i" -lt 10 ]; then
      echo "  role not yet assumable, retrying ($i/10)..."; sleep 5
    else
      cat /tmp/xgoduck-dashboard-create.err >&2; exit 1
    fi
  done
fi
rm -f "$TMPZIP" /tmp/xgoduck-dashboard-create.err

# --- 4. HTTP API -----------------------------------------------------------
echo "== HTTP API: $API_NAME"
LAMBDA_ARN=$(aws lambda get-function --function-name "$FUNCTION_NAME" --region "$AWS_REGION" \
  --query Configuration.FunctionArn --output text)
API_ID=$(aws apigatewayv2 get-apis --region "$AWS_REGION" \
  --query "Items[?Name=='$API_NAME'].ApiId" --output text)
if [ -z "$API_ID" ] || [ "$API_ID" = "None" ]; then
  API_ID=$(aws apigatewayv2 create-api --region "$AWS_REGION" --name "$API_NAME" \
    --protocol-type HTTP --target "$LAMBDA_ARN" --query ApiId --output text)
  echo "  created API $API_ID (quick-create: integration + \$default route + auto-deploy stage)"
else
  echo "  API $API_ID already exists"
fi
STATEMENT_ID="apigw-$API_ID"
aws lambda add-permission --function-name "$FUNCTION_NAME" --region "$AWS_REGION" \
  --statement-id "$STATEMENT_ID" --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$AWS_REGION:$ACCOUNT_ID:$API_ID/*/*" >/dev/null 2>&1 || true

URL=$(aws apigatewayv2 get-api --api-id "$API_ID" --region "$AWS_REGION" --query ApiEndpoint --output text)
echo
echo "Done. API: $URL/"
echo "dashboard.html calls the API at its API_BASE constant. If that isn't $URL/,"
echo "change API_BASE and push, so GitHub Pages publishes the page with it."
echo "Each person signs in with their own /IOTCONNECT solution key, environment,"
echo "email and password - nothing was baked into this deployment."
