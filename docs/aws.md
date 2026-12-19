# Deploy the reviewer demo on AWS

Use a team sandbox account and public or synthetic documents. Sign in as `owner` with ReviewerPassword to access the original workspace. Assign each panel member a different login. The application scopes cases, revisions, jobs and uploads by account. All demo reviewers have the same capabilities inside their own workspace. The bucket and Lambda execution roles remain shared. The web Lambda serves the desk through API Gateway. Uploads go to a private S3 bucket in chunks. An SQS worker processes the filing and writes a versioned case. The worker can call Textract for scanned pages.

## Before deployment

Deactivate any AWS access key previously shared in chat. Review its recent use with the account owner. On Windows install AWS CLI v2, AWS SAM CLI and Docker Desktop. Start Docker with Linux containers. Configure the sandbox's named profile using your account's sign-in method. For an IAM Identity Center account run these commands.

```powershell
aws configure sso --profile aureka
aws sso login --profile aureka
aws sts get-caller-identity --profile aureka
```

Check the returned account ID against your sandbox account. Obtain an authorized deployment role for CloudFormation and the resources in template.yaml. Choose the region permitted for your sandbox. The examples below use Mumbai.

## Build and deploy

From the root of the downloaded repository run the following lines in PowerShell. The first command copies an allowlist of application files and synthetic fixtures to a fresh temporary folder.

```powershell
$stageLog = .\Prepare-AWS.ps1
$stagePath = $stageLog[0] -replace '^Clean SAM source directory: ', ''
Set-Location -LiteralPath $stagePath
sam validate --profile aureka --region ap-south-1
sam build --use-container
sam deploy --guided --profile aureka --region ap-south-1
```

Continue after each command succeeds. Choose stack name archimedes-prototype. Enter a new random reviewer password of at least 16 characters and a separate random session key of at least 32 characters from your password manager. Set Owner to your team name. Review the change set and generated IAM roles. Keep rollback enabled and choose N for saving arguments to the configuration file. API Gateway is internet reachable and Flask requires a password. Keep the owner password private. For the optional ReviewerCodes parameter, generate one high-entropy code per reviewer in a private terminal. Each output line contains the username, private login code and configuration entry. Pass only the final column joined with semicolons as ReviewerCodes. Keep the codes out of Git, slides and logs. Never reuse a username for a different person because case access follows the username.

```sh
python -c "import secrets,hashlib; name='panel1'; code=secrets.token_urlsafe(24); print(name,code,name+':'+hashlib.sha256(code.encode()).hexdigest())"
```

For example, the format for two accounts is `panel1:<digest>;panel2:<digest>`. Use random codes only. Rotate or remove the matching entry to invalidate sessions. This is a demo access model. Production use requires managed identities, role enforcement and audit retention controls.

## Verify the hosted URL

1. Open the ReviewDesk URL from the stack Outputs in a private browser window. Confirm that it requests a username and password. Assign a separate application login to each reviewer through the organizer-approved private channel. Keep the owner login and AWS credentials out of the handoff.
2. Sign in and select **Start synthetic review exercise**. Open Review and inspect the competing price and its source.
3. Create a separate Mainboard case. Upload one public RHP up to 32 MiB. Wait for the worker, reload the case and open a source citation. This checks SQS, Lambda and S3 in your account.
4. Download and open the working, note, exceptions and audit files. Reopen the case in a second signed-in session and confirm its latest revision is present. Share the URL after this check.
5. For a stuck upload, inspect the Worker CloudWatch log and the DeadLetters queue in this stack. For build failures check Docker is running in Linux mode. The full OCR and live AWS path require testing in the deployed account.

## After judging

Export the cases you need to retain. When authorized to discard the sandbox cases, empty this stack's case bucket and run `sam delete --stack-name archimedes-prototype --profile aureka --region ap-south-1`. Confirm removal in CloudFormation and check for retained resources or deployment artifacts.

[AWS SAM build guide](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/using-sam-cli-build.html) · [AWS SAM deployment guide](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/using-sam-cli-deploy.html)
