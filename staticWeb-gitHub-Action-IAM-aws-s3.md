# Static Website Deployment on AWS S3 with GitHub Actions

![CI/CD](https://img.shields.io/badge/CI%2FCD-GitHub_Actions-2088FF?style=flat-square)
![IAM](https://img.shields.io/badge/IAM-least_privilege-DD344C?style=flat-square)
![S3](https://img.shields.io/badge/Amazon_S3-static_website-569A31?style=flat-square)
![CloudFront](https://img.shields.io/badge/CloudFront-in_progress-F59E0B?style=flat-square)

An automated deployment pipeline for the **Shri Hit Radha Prem Kunj** trust website. A push to the `main` branch syncs the site to Amazon S3 using GitHub Actions and a dedicated IAM user.

## Contents

- [Project summary](#project-summary)
- [Architecture](#architecture)
- [Phase 1: CI/CD pipeline to S3](#phase-1-cicd-pipeline-to-s3)
- [Phase 2: S3 static website hosting](#phase-2-s3-static-website-hosting)
- [Phase 3: HTTPS with CloudFront (in progress)](#phase-3-https-with-cloudfront-in-progress)
- [Remaining work](#remaining-work)
- [Security notes](#security-notes)
- [Lessons learned](#lessons-learned)

## Project summary

| Item | Value |
| --- | --- |
| Source repository | `mrPrijat/ShreeHit` (private) |
| S3 bucket | `shri-hit-radha-prem-kunj-website` |
| AWS Region | Asia Pacific (Hyderabad), `ap-south-2` |
| IAM user | `s3-gitHub-Action-ShreeHit` |
| Workflow file | `.github/workflows/deploy-to-s3.yml` |
| CloudFront distribution name | `shri-hit-radha-prem-kunj-cdn` (planned) |
| Custom domain | `hitradhapremkunj.com` (planned) |

| Phase | Status |
| --- | --- |
| 1. GitHub Actions deployment to S3 | Complete |
| 2. S3 static website hosting over HTTP | Completed and tested |
| 3. Private bucket, CloudFront, HTTPS | In progress |

## Architecture

Solid lines are built. Dotted lines are planned.

```mermaid
flowchart LR
    Dev([Developer]) -->|git push| Repo[GitHub repository]
    Repo --> GHA[GitHub Actions]
    GHA -->|aws s3 sync| S3[(Amazon S3 bucket)]
    S3 -.->|Origin Access Control| CF[Amazon CloudFront]
    GHA -.->|cache invalidation| CF
    DNS[DNS for custom domain] -.-> CF
    CF -.->|HTTPS| User([Visitor])
```

---

## Phase 1: CI/CD pipeline to S3

![Five steps to deploy to AWS S3 with GitHub Actions](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/1.png)

*Figure 1: Pipeline overview (reference diagram)*

### Step 1: Create a least-privilege IAM policy

The policy allows the pipeline to list one bucket and to read, write and delete objects inside it.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListBucket",
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::shri-hit-radha-prem-kunj-website"
    },
    {
      "Sid": "ReadWriteObjects",
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject",
        "s3:DeleteObject"
      ],
      "Resource": "arn:aws:s3:::shri-hit-radha-prem-kunj-website/*"
    }
  ]
}
```

![IAM policy editor showing the JSON policy](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/2.png)

*Figure 2: Policy defined in the IAM JSON editor*

### Step 2: Create an access key

For the IAM user `s3-gitHub-Action-ShreeHit`, create an access key with the **Command Line Interface (CLI)** use case.

![IAM access key use case selection](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/3.png)

*Figure 3: Access key creation*

### Step 3: Add GitHub repository secrets

Go to **Settings → Secrets and variables → Actions → New repository secret**.

| Secret | Purpose |
| --- | --- |
| `AWS_ACCESS_KEY_ID` | Access key ID of the IAM user |
| `AWS_SECRET_ACCESS_KEY` | Secret access key of the IAM user |
| `AWS_REGION` | Region of the bucket |
| `S3_BUCKET_NAME` | Target bucket name |

![Four repository secrets configured in GitHub](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/4.png)

*Figure 4: Repository secrets (values stay hidden)*

### Step 4: Write the workflow

File: `.github/workflows/deploy-to-s3.yml`

```yaml
name: Deploy to AWS S3

on:
  push:
    branches: [main]
  workflow_dispatch:   # lets you also run it manually from the Actions tab

permissions:
  contents: read

jobs:
  deploy:
    runs-on: ubuntu-latest

    steps:
      - name: Check out the code
        uses: actions/checkout@v4

      - name: Configure AWS credentials
        uses: aws-actions/configure-aws-credentials@v4
        with:
          aws-access-key-id: ${{ secrets.AWS_ACCESS_KEY_ID }}
          aws-secret-access-key: ${{ secrets.AWS_SECRET_ACCESS_KEY }}
          aws-region: ${{ secrets.AWS_REGION }}

      - name: Sync the website to S3
        env:
          BUCKET: ${{ secrets.S3_BUCKET_NAME }}
        run: |
          aws s3 sync . "s3://$BUCKET" \
            --delete \
            --exclude ".git/*" \
            --exclude ".github/*" \
            --exclude ".gitignore" \
            --exclude "*.py" \
            --exclude "*.pyc" \
            --exclude "*.txt" \
            --exclude "RadhaVallava.pdf"
```

| Setting | Effect |
| --- | --- |
| `push` to `main` | Deploys automatically |
| `workflow_dispatch` | Allows a manual run from the Actions tab |
| `permissions: contents: read` | Limits the workflow token to reading the repository |
| `--delete` | Removes bucket files that no longer exist in the repository |
| `--exclude` | Keeps repository metadata, scripts, text files and the source PDF out of the upload |

![Workflow file for a successful run](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/5.png)

*Figure 5: Workflow file as executed*

### Step 5: Run and verify

Run #3 was triggered manually on `main` (commit `930276a`) and succeeded. The total duration was 18 seconds.

![Successful GitHub Actions run](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/6.png)

*Figure 6: Successful deployment*

---

## Phase 2: S3 static website hosting

### Step 6: Enable static website hosting

In the bucket, open **Properties → Static website hosting** and enable it.

**Website endpoint:** `http://shri-hit-radha-prem-kunj-website.s3-website.ap-south-2.amazonaws.com`

![Static website hosting enabled on the bucket](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/7.png)

*Figure 7: Static website hosting enabled*

### Step 7: Allow public read access

1. Turn off **Block Public Access** for the bucket.
2. Enable ACLs (**Bucket owner preferred**).
3. Select the objects and make them public using ACLs.

Result: 81 objects (15.4 MB) updated, with 0 failures.

![Public access applied to 81 objects](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/8.png)

*Figure 8: Public access applied*

This was a temporary approach for testing. See [Lessons learned](#lessons-learned).

### Step 8: Test the live site

![Trust website loaded from the S3 website endpoint](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/9.png)

*Figure 9: Website served from S3 over HTTP*

The browser shows **Not secure** because S3 website endpoints do not support HTTPS. Phase 3 addresses this.

---

## Phase 3: HTTPS with CloudFront (in progress)

### Target design

CloudFront serves the site over HTTPS and reads from a private S3 bucket.

![CloudFront with a private S3 bucket and Route 53](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/10.png)

*Figure 10: Target architecture (reference diagram with an example domain)*

### Step 9: Make the bucket private

Disable ACLs (**Bucket owner enforced**):

![Object Ownership set to ACLs disabled](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/11.png)

*Figure 11: ACLs disabled*

Turn on **Block all public access**:

![Block all public access selected](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/12.png)

*Figure 12: Public access blocked*

Once these settings are saved, the S3 website endpoint no longer serves the site publicly. Visitors need the CloudFront distribution.

### Step 10: Configure the distribution

- **Name:** `shri-hit-radha-prem-kunj-cdn`
- **Type:** Single website configuration
- **Domain:** `hitradhapremkunj.com`

The console reported that the domain must be added later, because CloudFront could not configure it automatically.

![CloudFront distribution options](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/13.png)

*Figure 13: Distribution options*

### Step 11: Choose security protections

AWS WAF protections and Layer 7 DDoS protection were selected. The console estimate for this configuration is **$35.5 for 10 million requests per month**. Review this cost before creating the distribution.

![AWS WAF security protections](screenshoots-staticWeb-gitHub-Action-IAM-aws-s3/14.png)

*Figure 14: WAF configuration*

---

## Remaining work

- [ ] Create the distribution with the **S3 bucket** as origin (not the website endpoint), using **Origin Access Control (OAC)**
- [ ] Set **Default root object** to `index.html`
- [ ] Add the bucket policy below
- [ ] Register or verify the domain, request an ACM certificate in `us-east-1`, and point DNS to CloudFront
- [ ] Add cache invalidation to the workflow
- [ ] Verify the site over HTTPS

### Bucket policy for CloudFront

Replace `<ACCOUNT_ID>` and `<DISTRIBUTION_ID>` with your values.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AllowCloudFrontRead",
      "Effect": "Allow",
      "Principal": { "Service": "cloudfront.amazonaws.com" },
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::shri-hit-radha-prem-kunj-website/*",
      "Condition": {
        "StringEquals": {
          "AWS:SourceArn": "arn:aws:cloudfront::<ACCOUNT_ID>:distribution/<DISTRIBUTION_ID>"
        }
      }
    }
  ]
}
```

### Cache invalidation step

Add this to the end of the workflow. It also needs a `CLOUDFRONT_DISTRIBUTION_ID` secret and the `cloudfront:CreateInvalidation` permission on the IAM user.

```yaml
      - name: Invalidate CloudFront cache
        run: |
          aws cloudfront create-invalidation \
            --distribution-id "${{ secrets.CLOUDFRONT_DISTRIBUTION_ID }}" \
            --paths "/*"
```

## Security notes

- Credentials are stored as GitHub secrets and never written into the code.
- The IAM policy is limited to four S3 actions on a single bucket.
- Access keys are long-term credentials. Rotate them regularly, or replace them with **GitHub OIDC** and an IAM role.

## Lessons learned

- **ACLs do not suit automated deployment.** `aws s3 sync` uploads objects as private by default, so files uploaded by later runs would not be public.
- **S3 website hosting is HTTP only.** HTTPS requires CloudFront or a similar service in front.
- **`--delete` skips excluded files.** If `RadhaVallava.pdf` was uploaded earlier, remove it from the bucket manually.
- **`--exclude "*.txt"` also excludes `robots.txt`.** Adjust the pattern if the site needs that file.