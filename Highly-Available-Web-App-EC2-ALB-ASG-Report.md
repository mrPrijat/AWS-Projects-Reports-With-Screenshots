# Highly Available Web Application on AWS: EC2, ALB and Auto Scaling

![AWS](https://img.shields.io/badge/AWS-Cloud-232F3E?logo=amazonaws&logoColor=white)
![Region](https://img.shields.io/badge/Region-ap--south--2%20(Hyderabad)-blue)
![Compute](https://img.shields.io/badge/Compute-EC2%20t3.micro-orange)
![Load balancing](https://img.shields.io/badge/Load%20balancing-ALB-8C4FFF)
![Scaling](https://img.shields.io/badge/Scaling-Auto%20Scaling%20Group-green)

A hands-on project report: a web application that stays available when a server or an Availability Zone fails, and that adds or removes servers on its own as load changes. The report documents the build step by step, the tests that prove the behaviour, and what the evidence shows, with a screenshot for every stage.

**Author:** Prince Biswas ([mrPrijat](https://github.com/mrPrijat)) | **Build dates:** 19 to 20 December 2026 | **Times in this report are IST (UTC+05:30)**

---

## Table of contents

1. [Overview](#1-overview)
2. [Architecture](#2-architecture)
3. [Resources and configuration](#3-resources-and-configuration)
4. [Implementation walkthrough](#4-implementation-walkthrough)
5. [Validation and testing](#5-validation-and-testing)
6. [Findings and observations](#6-findings-and-observations)
7. [Security design](#7-security-design)
8. [Cost and cleanup](#8-cost-and-cleanup)
9. [Lessons learned and next steps](#9-lessons-learned-and-next-steps)

---

## 1. Overview

**Goal.** Deploy a web application that is highly available and scales automatically, using only managed AWS building blocks and no manually run servers.

**Approach.** Two Apache web servers run in private subnets in two Availability Zones (AZs). An internet-facing Application Load Balancer (ALB) is the only public entry point. An Auto Scaling Group (ASG) builds every server from one launch template, replaces unhealthy servers, and scales between its limits on average CPU utilization.

**Result at a glance**

| Capability | How it was proven | Outcome |
| --- | --- | --- |
| Load balancing across AZs | Browser refresh and 1000 requests through the ALB (Figures 46 to 50) | Two instances in two AZs served traffic; the split was 499 / 501 |
| Recovery from instance loss | Terminated a running instance during a request loop (Figures 51 to 55) | A few failed requests, then the ASG launched a replacement and service continued |
| Recovery from application failure | Stopped Apache on one instance (Figures 57 to 62) | Health check failed, the ALB stopped routing to it, the ASG replaced it, 2 of 2 targets healthy again |
| Scale out | CPU load on both instances (Figures 63 to 72) | Alarm fired and the ASG raised capacity from 2 to 4; 4 of 4 targets healthy |
| Scale in | Load removed (Figure 80) | The ASG returned from 4 to 2 through the low-CPU alarm |
| AZ-level resilience | Removed one AZ from the ASG, then restored it (Figures 73 to 84) | Capacity moved to the surviving AZ and was rebalanced after the AZ returned |

**Tech stack:** Amazon VPC, EC2 (Amazon Linux 2023, t3.micro), Elastic Load Balancing (ALB), EC2 Auto Scaling, IAM, Systems Manager Session Manager, CloudWatch.

---

## 2. Architecture

The diagrams below show the intended design. The note after them explains where the deployment documented in this report differs.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/85.png?raw=true" alt="Diagram 1: High-level architecture: users reach the Application Load Balancer, which sends traffic to web servers in private subnets in two Availability Zones; each AZ has its own NAT gateway for outbound traffic." width="727">
  <br>
  <sub><b>Diagram 1.</b> High-level architecture: users reach the Application Load Balancer, which sends traffic to web servers in private subnets in two Availability Zones; each AZ has its own NAT gateway for outbound traffic.</sub>
</p>


**Request path.** Users reach the ALB on HTTP port 80 through the internet gateway. The ALB forwards each request to a healthy target in the target group `ha-tg`. The servers accept port 80 only from the ALB's security group.

**Outbound path.** The servers have no public IP address. Package installs and Session Manager traffic leave over HTTPS 443 through the NAT gateway in the server's own AZ.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/86.png?raw=true" alt="Diagram 2: Detailed architecture with ports, protocols, route tables, security group rules, health check and Auto Scaling settings." width="823">
  <br>
  <sub><b>Diagram 2.</b> Detailed architecture with ports, protocols, route tables, security group rules, health check and Auto Scaling settings.</sub>
</p>


> **Note on the diagrams.** They show the intended design, with the Availability Zone labels `ap-south-1a` and `ap-south-1b` and an Auto Scaling minimum of 2. The deployment documented in this report ran in `ap-south-2a` and `ap-south-2b` (Hyderabad), and the group was created with a minimum of 0 (see [Findings](#6-findings-and-observations), item 3).

**Key design decisions**

| Decision | Reason |
| --- | --- |
| Servers in private subnets | They cannot be reached directly from the internet |
| One NAT gateway per AZ | Each AZ keeps outbound access if the other AZ fails |
| Security group referencing (`ha-ec2-sg` allows `ha-alb-sg`) | Only the load balancer can reach the servers, whatever its IP addresses are |
| Launch template instead of hand-built instances | The ASG creates every server from the same recipe; any server is replaceable |
| ELB health checks on the ASG | A server whose web service is down is replaced, not just removed from rotation |
| Session Manager instead of SSH | No inbound admin port and no key pairs |
| IMDSv2 only | Blocks the legacy metadata API |
| Target tracking on average CPU (50) | The ASG manages its own alarms and adds or removes capacity automatically |

---

## 3. Resources and configuration

| Component | Name | Configuration (as shown in the screenshots) |
| --- | --- | --- |
| Region and AZs | n/a | Asia Pacific (Hyderabad) `ap-south-2`; AZs `ap-south-2a` and `ap-south-2b` |
| VPC | `ha-vpc` | `10.0.0.0/16`; DNS resolution and DNS hostnames enabled |
| Public subnets | `ha-public-a`, `ha-public-b` | `10.0.1.0/24` (2a), `10.0.2.0/24` (2b); auto-assign public IPv4 enabled (shown for `ha-public-a`) |
| Private subnets | `ha-private-a`, `ha-private-b` | `10.0.3.0/24` (2a), `10.0.4.0/24` (2b) |
| Internet gateway | `ha-igw` | Attached to `ha-vpc` |
| NAT gateways | `ha-nat-a`, `ha-nat-b` | Public, zonal; one in each public subnet, each with its own Elastic IP |
| Route tables | `ha-public-rt`, `ha-private-rt-a`, `ha-private-rt-b` | Public: `0.0.0.0/0` to the internet gateway. Private: `0.0.0.0/0` to the NAT gateway in the same AZ |
| Security group | `ha-alb-sg` | Inbound HTTP 80 from `0.0.0.0/0`; outbound HTTP 80 to `ha-ec2-sg` |
| Security group | `ha-ec2-sg` | Inbound HTTP 80 from `ha-alb-sg` only; outbound all traffic |
| IAM role | `ha-ec2-role` | Trusts `ec2.amazonaws.com`; policy `AmazonSSMManagedInstanceCore`; instance profile of the same name |
| Launch template | `ha-web-lt` | Version 1 "Apache web server v1"; Amazon Linux 2023 AMI; `t3.micro`; no key pair; IMDSv2 only; detailed monitoring on; user data installs Apache |
| Target group | `ha-tg` | Instance targets, HTTP 80; health check `GET /health`, expects 200, 15 s interval, 5 s timeout, 2 healthy / 2 unhealthy thresholds; deregistration delay 30 s |
| Load balancer | `ha-alb` | Internet-facing, IPv4, both public subnets, `ha-alb-sg`; listener HTTP:80 forwards to `ha-tg` |
| Auto Scaling Group | `ha-asg` | Private subnets in 2a and 2b, balanced best effort; ELB health checks with 180 s grace; desired 2, minimum 0 (as created), maximum 4; target tracking on average CPU at 50; group metrics on |

**User data (abridged).** The launch template installs and starts Apache, reads the instance ID and AZ with IMDSv2, writes an index page that prints them, and writes a plain `/health` file for the load balancer. The page title in the actual template was customised.

```bash
#!/bin/bash
set -euxo pipefail
dnf install -y httpd
systemctl enable --now httpd

TOKEN=$(curl -s -X PUT "http://169.254.169.254/latest/api/token" \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
IID=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/instance-id)
AZ=$(curl -s -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/placement/availability-zone)

# index.html prints: Healthy from ${IID}, Availability Zone: ${AZ}, Private hostname
echo "ok" > /var/www/html/health
```

---

## 4. Implementation walkthrough

### 4.1 VPC and DNS

The VPC uses `10.0.0.0/16` with DNS resolution and DNS hostnames enabled. The early screenshots show the VPC's name tag as `ha`; later screenshots show it as `ha-vpc`.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/1.png?raw=true" alt="Figure 1: Edit VPC settings: DNS resolution and DNS hostnames enabled (console region Asia Pacific (Hyderabad))." width="900">
  <br>
  <sub><b>Figure 1.</b> Edit VPC settings: DNS resolution and DNS hostnames enabled (console region Asia Pacific (Hyderabad)).</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/2.png?raw=true" alt="Figure 2: Close-up of the VPC DNS settings." width="900">
  <br>
  <sub><b>Figure 2.</b> Close-up of the VPC DNS settings.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/3.png?raw=true" alt="Figure 3: VPC resource map before any subnets exist: 0 subnets and the default route table only." width="900">
  <br>
  <sub><b>Figure 3.</b> VPC resource map before any subnets exist: 0 subnets and the default route table only.</sub>
</p>


### 4.2 Subnets

Four `/24` subnets split across two AZs: public subnets for the load balancer and NAT gateways, private subnets for the servers. Public subnet `ha-public-a` has auto-assign public IPv4 enabled.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/4.png?raw=true" alt="Figure 4: Subnet list: ha-public-a/b (10.0.1.0/24, 10.0.2.0/24) and ha-private-a/b (10.0.3.0/24, 10.0.4.0/24), all Available." width="900">
  <br>
  <sub><b>Figure 4.</b> Subnet list: ha-public-a/b (10.0.1.0/24, 10.0.2.0/24) and ha-private-a/b (10.0.3.0/24, 10.0.4.0/24), all Available.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/5.png?raw=true" alt="Figure 5: Auto-assign public IPv4 address enabled on ha-public-a." width="866">
  <br>
  <sub><b>Figure 5.</b> Auto-assign public IPv4 address enabled on ha-public-a.</sub>
</p>


### 4.3 NAT gateways

One zonal public NAT gateway per AZ, each in its public subnet with its own Elastic IP, so each AZ's private subnet has an independent outbound path.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/6.png?raw=true" alt="Figure 6: Create NAT gateway ha-nat-a: zonal, public, in ha-public-a, with an Elastic IP." width="900">
  <br>
  <sub><b>Figure 6.</b> Create NAT gateway ha-nat-a: zonal, public, in ha-public-a, with an Elastic IP.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/7.png?raw=true" alt="Figure 7: Create NAT gateway ha-nat-b in ha-public-b with a newly allocated Elastic IP." width="900">
  <br>
  <sub><b>Figure 7.</b> Create NAT gateway ha-nat-b in ha-public-b with a newly allocated Elastic IP.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/8.png?raw=true" alt="Figure 8: Both NAT gateways (ha-nat-a and ha-nat-b) are public, zonal and Available." width="900">
  <br>
  <sub><b>Figure 8.</b> Both NAT gateways (ha-nat-a and ha-nat-b) are public, zonal and Available.</sub>
</p>


### 4.4 Route tables

The public route table sends `0.0.0.0/0` to the internet gateway and is associated with both public subnets. Each private route table sends `0.0.0.0/0` to the NAT gateway in its own AZ and is associated with the matching private subnet.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/9.png?raw=true" alt="Figure 9: ha-public-rt: 0.0.0.0/0 routes to the internet gateway." width="900">
  <br>
  <sub><b>Figure 9.</b> ha-public-rt: 0.0.0.0/0 routes to the internet gateway.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/10.png?raw=true" alt="Figure 10: Public route table subnet associations: ha-public-a and ha-public-b." width="900">
  <br>
  <sub><b>Figure 10.</b> Public route table subnet associations: ha-public-a and ha-public-b.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/11.png?raw=true" alt="Figure 11: ha-private-rt-a: 0.0.0.0/0 routes to NAT gateway ha-nat-a." width="900">
  <br>
  <sub><b>Figure 11.</b> ha-private-rt-a: 0.0.0.0/0 routes to NAT gateway ha-nat-a.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/12.png?raw=true" alt="Figure 12: Private route table A is associated with ha-private-a." width="900">
  <br>
  <sub><b>Figure 12.</b> Private route table A is associated with ha-private-a.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/13.png?raw=true" alt="Figure 13: ha-private-rt-b: 0.0.0.0/0 routes to NAT gateway ha-nat-b." width="900">
  <br>
  <sub><b>Figure 13.</b> ha-private-rt-b: 0.0.0.0/0 routes to NAT gateway ha-nat-b.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/14.png?raw=true" alt="Figure 14: ha-private-rt-b is associated with ha-private-b (10.0.4.0/24)." width="900">
  <br>
  <sub><b>Figure 14.</b> ha-private-rt-b is associated with ha-private-b (10.0.4.0/24).</sub>
</p>


### 4.5 Network verification

The resource map confirms the finished network: four subnets across two AZs, four route tables, the internet gateway and both NAT gateways.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/15.png?raw=true" alt="Figure 15: VPC resource map with all details: four subnets across ap-south-2a and 2b, four route tables, ha-igw and two NAT gateways." width="900">
  <br>
  <sub><b>Figure 15.</b> VPC resource map with all details: four subnets across ap-south-2a and 2b, four route tables, ha-igw and two NAT gateways.</sub>
</p>


### 4.6 Security groups

`ha-alb-sg` accepts HTTP 80 from the internet. `ha-ec2-sg` accepts HTTP 80 only from `ha-alb-sg`, which is a reference to the group, not an IP range. Diagram 3 shows the rules and the traffic they allow.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/87.png?raw=true" alt="Diagram 3: Security group rules: HTTP on TCP 80 is allowed from the internet to the load balancer and from the load balancer to the servers; direct access to the servers is blocked." width="749">
  <br>
  <sub><b>Diagram 3.</b> Security group rules: HTTP on TCP 80 is allowed from the internet to the load balancer and from the load balancer to the servers; direct access to the servers is blocked.</sub>
</p>


The console screenshots below show the rules as configured.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/16.png?raw=true" alt="Figure 16: ha-alb-sg: a single inbound rule, HTTP on TCP port 80." width="900">
  <br>
  <sub><b>Figure 16.</b> ha-alb-sg: a single inbound rule, HTTP on TCP port 80.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/17.png?raw=true" alt="Figure 17: Create ha-ec2-sg: inbound HTTP 80 whose source is the ha-alb-sg security group; outbound all traffic." width="900">
  <br>
  <sub><b>Figure 17.</b> Create ha-ec2-sg: inbound HTTP 80 whose source is the ha-alb-sg security group; outbound all traffic.</sub>
</p>


### 4.7 IAM role for Session Manager

`ha-ec2-role` lets the instances register with Systems Manager, so a shell can be opened through the console without SSH or key pairs.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/18.png?raw=true" alt="Figure 18: IAM role, step 1: trusted entity type AWS service, use case EC2." width="900">
  <br>
  <sub><b>Figure 18.</b> IAM role, step 1: trusted entity type AWS service, use case EC2.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/19.png?raw=true" alt="Figure 19: IAM role, step 2: the AWS managed policy AmazonSSMManagedInstanceCore selected." width="900">
  <br>
  <sub><b>Figure 19.</b> IAM role, step 2: the AWS managed policy AmazonSSMManagedInstanceCore selected.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/20.png?raw=true" alt="Figure 20: Review: ha-ec2-role trusts ec2.amazonaws.com with AmazonSSMManagedInstanceCore attached." width="900">
  <br>
  <sub><b>Figure 20.</b> Review: ha-ec2-role trusts ec2.amazonaws.com with AmazonSSMManagedInstanceCore attached.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/21.png?raw=true" alt="Figure 21: Role ha-ec2-role created, with its instance profile." width="900">
  <br>
  <sub><b>Figure 21.</b> Role ha-ec2-role created, with its instance profile.</sub>
</p>


### 4.8 Tightening the load balancer's outbound rule

The default allow-all outbound rule on `ha-alb-sg` was replaced with HTTP 80 towards `ha-ec2-sg` only. The checkpoint table summarises both groups.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/22.png?raw=true" alt="Figure 22: ha-alb-sg outbound rule restricted to HTTP 80 towards the ha-ec2-sg security group." width="900">
  <br>
  <sub><b>Figure 22.</b> ha-alb-sg outbound rule restricted to HTTP 80 towards the ha-ec2-sg security group.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/23.png?raw=true" alt="Figure 23: Checkpoint table: inbound and outbound rules of ha-alb-sg and ha-ec2-sg." width="784">
  <br>
  <sub><b>Figure 23.</b> Checkpoint table: inbound and outbound rules of ha-alb-sg and ha-ec2-sg.</sub>
</p>


### 4.9 Launch template

`ha-web-lt` defines the server: Amazon Linux 2023, `t3.micro`, the `ha-ec2-sg` security group, the `ha-ec2-role` instance profile, IMDSv2 only, detailed monitoring and the user data script. No subnet and no key pair are set; the ASG chooses the subnets.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/24.png?raw=true" alt="Figure 24: Launch template ha-web-lt using the Amazon Linux 2023 AMI." width="873">
  <br>
  <sub><b>Figure 24.</b> Launch template ha-web-lt using the Amazon Linux 2023 AMI.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/25.png?raw=true" alt="Figure 25: Instance type t3.micro, no key pair, no subnet, security group ha-ec2-sg." width="788">
  <br>
  <sub><b>Figure 25.</b> Instance type t3.micro, no key pair, no subnet, security group ha-ec2-sg.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/26.png?raw=true" alt="Figure 26: IAM instance profile ha-ec2-role attached to the template." width="801">
  <br>
  <sub><b>Figure 26.</b> IAM instance profile ha-ec2-role attached to the template.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/27.png?raw=true" alt="Figure 27: Detailed CloudWatch monitoring enabled." width="736">
  <br>
  <sub><b>Figure 27.</b> Detailed CloudWatch monitoring enabled.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/28.png?raw=true" alt="Figure 28: Instance metadata set to IMDSv2 only (token required)." width="598">
  <br>
  <sub><b>Figure 28.</b> Instance metadata set to IMDSv2 only (token required).</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/29.png?raw=true" alt="Figure 29: User data script: installs Apache, writes the index page and the /health file using IMDSv2." width="663">
  <br>
  <sub><b>Figure 29.</b> User data script: installs Apache, writes the index page and the /health file using IMDSv2.</sub>
</p>


### 4.10 Target group

`ha-tg` registers instance targets on HTTP 80. The health check calls `/health`, expects 200, and runs every 15 seconds with a 2 / 2 threshold, so a server joins or leaves rotation in about 30 seconds. The deregistration delay is 30 seconds.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/30.png?raw=true" alt="Figure 30: Target group, step 1: target type Instances." width="900">
  <br>
  <sub><b>Figure 30.</b> Target group, step 1: target type Instances.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/31.png?raw=true" alt="Figure 31: Target group ha-tg: HTTP port 80 in ha-vpc with health check path /health." width="796">
  <br>
  <sub><b>Figure 31.</b> Target group ha-tg: HTTP port 80 in ha-vpc with health check path /health.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/32.png?raw=true" alt="Figure 32: Advanced health check: 2 healthy, 2 unhealthy, 5 s timeout, 15 s interval, success code 200." width="900">
  <br>
  <sub><b>Figure 32.</b> Advanced health check: 2 healthy, 2 unhealthy, 5 s timeout, 15 s interval, success code 200.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/33.png?raw=true" alt="Figure 33: Deregistration delay set to 30 seconds." width="900">
  <br>
  <sub><b>Figure 33.</b> Deregistration delay set to 30 seconds.</sub>
</p>


### 4.11 Application Load Balancer

`ha-alb` is internet-facing and mapped to both public subnets, with `ha-alb-sg` attached. Its HTTP:80 listener forwards to `ha-tg`.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/34.png?raw=true" alt="Figure 34: Load balancer basics: ha-alb, internet-facing, IPv4." width="900">
  <br>
  <sub><b>Figure 34.</b> Load balancer basics: ha-alb, internet-facing, IPv4.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/35.png?raw=true" alt="Figure 35: Network mapping: ha-vpc with ha-public-a and ha-public-b in ap-south-2a and 2b." width="900">
  <br>
  <sub><b>Figure 35.</b> Network mapping: ha-vpc with ha-public-a and ha-public-b in ap-south-2a and 2b.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/36.png?raw=true" alt="Figure 36: Security group ha-alb-sg attached to the load balancer." width="900">
  <br>
  <sub><b>Figure 36.</b> Security group ha-alb-sg attached to the load balancer.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/37.png?raw=true" alt="Figure 37: Listener HTTP:80 forwards to target group ha-tg." width="900">
  <br>
  <sub><b>Figure 37.</b> Listener HTTP:80 forwards to target group ha-tg.</sub>
</p>


### 4.12 Auto Scaling Group

`ha-asg` launches servers from `ha-web-lt` into the two private subnets, registers them in `ha-tg`, and uses ELB health checks with a 180 second grace period. A target tracking policy keeps average CPU near 50. Group metrics are published to CloudWatch.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/38.png?raw=true" alt="Figure 38: Auto Scaling group ha-asg created from launch template ha-web-lt (version Default 1)." width="900">
  <br>
  <sub><b>Figure 38.</b> Auto Scaling group ha-asg created from launch template ha-web-lt (version Default 1).</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/39.png?raw=true" alt="Figure 39: ASG network: ha-vpc with private subnets ha-private-a and ha-private-b, balanced best effort." width="900">
  <br>
  <sub><b>Figure 39.</b> ASG network: ha-vpc with private subnets ha-private-a and ha-private-b, balanced best effort.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/40.png?raw=true" alt="Figure 40: ASG attached to the existing target group ha-tg of load balancer ha-alb." width="900">
  <br>
  <sub><b>Figure 40.</b> ASG attached to the existing target group ha-tg of load balancer ha-alb.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/41.png?raw=true" alt="Figure 41: Elastic Load Balancing health checks turned on with a 180 s grace period." width="900">
  <br>
  <sub><b>Figure 41.</b> Elastic Load Balancing health checks turned on with a 180 s grace period.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/42.png?raw=true" alt="Figure 42: Group size and scaling: desired 2, minimum 0, maximum 4; target tracking on average CPU at 50." width="900">
  <br>
  <sub><b>Figure 42.</b> Group size and scaling: desired 2, minimum 0, maximum 4; target tracking on average CPU at 50.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/43.png?raw=true" alt="Figure 43: Additional settings: group metrics collection in CloudWatch enabled." width="900">
  <br>
  <sub><b>Figure 43.</b> Additional settings: group metrics collection in CloudWatch enabled.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/44.png?raw=true" alt="Figure 44: Tags step, as entered (see Findings, item 4)." width="647">
  <br>
  <sub><b>Figure 44.</b> Tags step, as entered (see Findings, item 4).</sub>
</p>


The activity history confirms the first launch: two instances started when the group was created and capacity moved from 0 to 2.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/45.png?raw=true" alt="Figure 45: ASG activity history: two instances launched, desired capacity changed from 0 to 2." width="900">
  <br>
  <sub><b>Figure 45.</b> ASG activity history: two instances launched, desired capacity changed from 0 to 2.</sub>
</p>


---

## 5. Validation and testing

All tests used the load balancer's DNS name. Times are IST.

### 5.1 Load balancing across AZs

Opening the ALB URL returned the page from one instance; a refresh returned it from an instance in the other AZ. The load balancer shows two healthy targets, and 1000 requests were split 499 / 501 between the two instances.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/46.png?raw=true" alt="Figure 46: The ALB DNS name responds: Healthy from i-035d885963ec64003 in ap-south-2b." width="861">
  <br>
  <sub><b>Figure 46.</b> The ALB DNS name responds: Healthy from i-035d885963ec64003 in ap-south-2b.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/47.png?raw=true" alt="Figure 47: After a refresh the same URL is served by i-026a6c44a10fbba06 in ap-south-2a." width="900">
  <br>
  <sub><b>Figure 47.</b> After a refresh the same URL is served by i-026a6c44a10fbba06 in ap-south-2a.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/48.png?raw=true" alt="Figure 48: ha-alb is Active; the HTTP:80 listener forwards to ha-tg with two healthy targets." width="900">
  <br>
  <sub><b>Figure 48.</b> ha-alb is Active; the HTTP:80 listener forwards to ha-tg with two healthy targets.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/49.png?raw=true" alt="Figure 49: 1000 requests through the ALB split 499 / 501 across the two instances (the first attempt shows a local grep permission error before the re-run)." width="830">
  <br>
  <sub><b>Figure 49.</b> 1000 requests through the ALB split 499 / 501 across the two instances (the first attempt shows a local grep permission error before the re-run).</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/50.png?raw=true" alt="Figure 50: Baseline status loop: HTTP 200 from two instances." width="900">
  <br>
  <sub><b>Figure 50.</b> Baseline status loop: HTTP 200 from two instances.</sub>
</p>


### 5.2 Test 1: terminate an instance

A status loop requested the site every second while one instance was terminated. Three requests between 14:47:57 and 14:48:07 returned HTTP 000 (curl got no answer within its 3 second timeout, because the ALB was still sending some requests to the terminated target). The remaining instance kept serving, and the ASG launched a replacement at 14:48:55. The replacement was answering requests from 14:50:06, and the target group returned to two healthy targets.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/51.png?raw=true" alt="Figure 51: Terminating instance i-00d9a855a1e528796 while the status loop runs." width="900">
  <br>
  <sub><b>Figure 51.</b> Terminating instance i-00d9a855a1e528796 while the status loop runs.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/52.png?raw=true" alt="Figure 52: After termination: a few failed requests (HTTP 000), then service continues on the remaining instance." width="900">
  <br>
  <sub><b>Figure 52.</b> After termination: a few failed requests (HTTP 000), then service continues on the remaining instance.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/53.png?raw=true" alt="Figure 53: Target group ha-tg with a single healthy target during recovery." width="900">
  <br>
  <sub><b>Figure 53.</b> Target group ha-tg with a single healthy target during recovery.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/54.png?raw=true" alt="Figure 54: ASG activity: the terminated instance is waiting for ELB connection draining." width="900">
  <br>
  <sub><b>Figure 54.</b> ASG activity: the terminated instance is waiting for ELB connection draining.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/55.png?raw=true" alt="Figure 55: ASG launched replacement i-002a832ca4f2eaaed; the status loop shows it answering." width="900">
  <br>
  <sub><b>Figure 55.</b> ASG launched replacement i-002a832ca4f2eaaed; the status loop shows it answering.</sub>
</p>


### 5.3 Test 2: stop the application, not the machine

A Session Manager shell was opened on one instance (no SSH) and Apache was stopped with `sudo systemctl stop httpd`. The EC2 status checks still passed (Figure 58), which shows why the ASG needs ELB health checks. Until the ALB marked the target unhealthy, requests sent to it failed: seven HTTP 502 responses appeared between 14:52:15 and 14:52:33, mixed with normal 200 responses from the healthy instance. The target was then drained and the ASG replaced the instance. One instance served all traffic until the replacement joined, and the target group again showed 2 of 2 healthy.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/56.png?raw=true" alt="Figure 56: EC2 Connect menu offering SSM Session Manager." width="900">
  <br>
  <sub><b>Figure 56.</b> EC2 Connect menu offering SSM Session Manager.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/57.png?raw=true" alt="Figure 57: Session Manager shell on i-002a832ca4f2eaaed running sudo systemctl stop httpd; from 14:52:15 the status loop starts returning HTTP 502." width="900">
  <br>
  <sub><b>Figure 57.</b> Session Manager shell on i-002a832ca4f2eaaed running sudo systemctl stop httpd; from 14:52:15 the status loop starts returning HTTP 502.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/58.png?raw=true" alt="Figure 58: EC2 still reports both running instances as 3/3 checks passed while Apache is stopped on one; the status loop shows seven 502s between 14:52:15 and 14:52:33, mixed with 200s from the healthy instance." width="900">
  <br>
  <sub><b>Figure 58.</b> EC2 still reports both running instances as 3/3 checks passed while Apache is stopped on one; the status loop shows seven 502s between 14:52:15 and 14:52:33, mixed with 200s from the healthy instance.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/59.png?raw=true" alt="Figure 59: ha-tg: one healthy target and one draining after the health check failed." width="900">
  <br>
  <sub><b>Figure 59.</b> ha-tg: one healthy target and one draining after the health check failed.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/60.png?raw=true" alt="Figure 60: ASG launches replacement i-0a9ca131d0e2b219c; the failed instance is in connection draining." width="900">
  <br>
  <sub><b>Figure 60.</b> ASG launches replacement i-0a9ca131d0e2b219c; the failed instance is in connection draining.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/61.png?raw=true" alt="Figure 61: Termination of the unhealthy instance completed." width="900">
  <br>
  <sub><b>Figure 61.</b> Termination of the unhealthy instance completed.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/62.png?raw=true" alt="Figure 62: ha-tg recovered: 2 of 2 targets healthy in ap-south-2a and 2b." width="900">
  <br>
  <sub><b>Figure 62.</b> ha-tg recovered: 2 of 2 targets healthy in ap-south-2a and 2b.</sub>
</p>


### 5.4 Test 3: scale out under load

`stress-ng --cpu 0 --timeout 900s` was run on both instances through Session Manager. The target-tracking high alarm went into the ALARM state at 15:17:44, and the ASG raised desired capacity from 2 to 4 at 15:17:54. Both new instances passed their health checks by about 15:20, all four targets were healthy across both AZs, and the status loop rotated across four instance IDs.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/63.png?raw=true" alt="Figure 63: stress-ng --cpu 0 --timeout 900s running on both instances through Session Manager." width="900">
  <br>
  <sub><b>Figure 63.</b> stress-ng --cpu 0 --timeout 900s running on both instances through Session Manager.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/64.png?raw=true" alt="Figure 64: Load still running; the status loop keeps returning 200." width="900">
  <br>
  <sub><b>Figure 64.</b> Load still running; the status loop keeps returning 200.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/65.png?raw=true" alt="Figure 65: Four instances running; two new ones still initializing." width="900">
  <br>
  <sub><b>Figure 65.</b> Four instances running; two new ones still initializing.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/66.png?raw=true" alt="Figure 66: The same instance list a few minutes later, with the status loop alongside." width="900">
  <br>
  <sub><b>Figure 66.</b> The same instance list a few minutes later, with the status loop alongside.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/67.png?raw=true" alt="Figure 67: CloudWatch: target-tracking AlarmHigh In alarm, AlarmLow OK." width="900">
  <br>
  <sub><b>Figure 67.</b> CloudWatch: target-tracking AlarmHigh In alarm, AlarmLow OK.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/68.png?raw=true" alt="Figure 68: AlarmHigh graph: CPU utilization rises to 100%, crossing the 50 threshold." width="900">
  <br>
  <sub><b>Figure 68.</b> AlarmHigh graph: CPU utilization rises to 100%, crossing the 50 threshold.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/69.png?raw=true" alt="Figure 69: ASG activity: AlarmHigh changes desired capacity from 2 to 4; new instances in warm-up." width="900">
  <br>
  <sub><b>Figure 69.</b> ASG activity: AlarmHigh changes desired capacity from 2 to 4; new instances in warm-up.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/70.png?raw=true" alt="Figure 70: ha-tg: 4 of 4 targets healthy across both Availability Zones." width="900">
  <br>
  <sub><b>Figure 70.</b> ha-tg: 4 of 4 targets healthy across both Availability Zones.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/71.png?raw=true" alt="Figure 71: ALB resource map with four healthy targets; the status loop rotates across four instance IDs." width="900">
  <br>
  <sub><b>Figure 71.</b> ALB resource map with four healthy targets; the status loop rotates across four instance IDs.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/72.png?raw=true" alt="Figure 72: Target-tracking alarms with their conditions: CPU above 50 for 3 minutes, below 37.5 for 15 minutes." width="900">
  <br>
  <sub><b>Figure 72.</b> Target-tracking alarms with their conditions: CPU above 50 for 3 minutes, below 37.5 for 15 minutes.</sub>
</p>


### 5.5 Scale in and AZ-failure drill

After the load stopped, the low-CPU alarm reduced the group from 4 to 3 at 15:44:55 and from 3 to 2 at 15:46:50 (Figure 80).

To simulate the loss of an AZ, `ha-private-a` was removed from the ASG's subnets at about 15:55. The ASG launched a replacement in `ap-south-2b`, drained and terminated the `ap-south-2a` instance, and the site kept answering from the healthy instance. After the subnet was added back at 16:00, the ASG launched an instance in `ap-south-2a` and terminated the surplus `ap-south-2b` instance, returning to one instance per AZ.


<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/73.png?raw=true" alt="Figure 73: AZ drill: editing the ASG network settings with both private subnets selected." width="900">
  <br>
  <sub><b>Figure 73.</b> AZ drill: editing the ASG network settings with both private subnets selected.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/74.png?raw=true" alt="Figure 74: ha-private-a removed; only ha-private-b remains selected." width="900">
  <br>
  <sub><b>Figure 74.</b> ha-private-a removed; only ha-private-b remains selected.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/75.png?raw=true" alt="Figure 75: ha-tg before the change: 2 healthy targets, one in ap-south-2a and one in ap-south-2b; the status loop alternates between both." width="900">
  <br>
  <sub><b>Figure 75.</b> ha-tg before the change: 2 healthy targets, one in ap-south-2a and one in ap-south-2b; the status loop alternates between both.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/76.png?raw=true" alt="Figure 76: A replacement target is registering (Initial) while the ap-south-2a target drains." width="900">
  <br>
  <sub><b>Figure 76.</b> A replacement target is registering (Initial) while the ap-south-2a target drains.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/77.png?raw=true" alt="Figure 77: The new target is Unhealthy while booting; the healthy instance keeps answering." width="900">
  <br>
  <sub><b>Figure 77.</b> The new target is Unhealthy while booting; the healthy instance keeps answering.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/78.png?raw=true" alt="Figure 78: ALB resource map: one healthy target and one still failing its first health checks." width="900">
  <br>
  <sub><b>Figure 78.</b> ALB resource map: one healthy target and one still failing its first health checks.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/79.png?raw=true" alt="Figure 79: Two running instances, both in ap-south-2b; the new one (i-0f3f40e08c222ddc3) is still initializing and starts answering at 15:56:16." width="900">
  <br>
  <sub><b>Figure 79.</b> Two running instances, both in ap-south-2b; the new one (i-0f3f40e08c222ddc3) is still initializing and starts answering at 15:56:16.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/80.png?raw=true" alt="Figure 80: ASG activity history: scale-out to 4, scale-in 4 to 3 to 2 by AlarmLow, and the zone-change events." width="900">
  <br>
  <sub><b>Figure 80.</b> ASG activity history: scale-out to 4, scale-in 4 to 3 to 2 by AlarmLow, and the zone-change events.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/81.png?raw=true" alt="Figure 81: Subnet selector: ha-private-a and ha-private-b selected again in ha-vpc." width="867">
  <br>
  <sub><b>Figure 81.</b> Subnet selector: ha-private-a and ha-private-b selected again in ha-vpc.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/82.png?raw=true" alt="Figure 82: Rebalancing: three running instances, two in ap-south-2b and a new one in ap-south-2a still initializing." width="734">
  <br>
  <sub><b>Figure 82.</b> Rebalancing: three running instances, two in ap-south-2b and a new one in ap-south-2a still initializing.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/83.png?raw=true" alt="Figure 83: The surplus ap-south-2b instance is gone; the ap-south-2a instance is initializing." width="743">
  <br>
  <sub><b>Figure 83.</b> The surplus ap-south-2b instance is gone; the ap-south-2a instance is initializing.</sub>
</p>

<p align="center">
  <img src="https://github.com/mrPrijat/AWS-Projects-Reports-With-Screenshots/blob/main/ASSISTS/screenshot-HighlyAvailableWebApp(EC2%2BALB%2BASG)/84.png?raw=true" alt="Figure 84: ASG history: zone added back, instance launched in 2a, surplus 2b instance terminated; the loop reaches the new instance." width="900">
  <br>
  <sub><b>Figure 84.</b> ASG history: zone added back, instance launched in 2a, surplus 2b instance terminated; the loop reaches the new instance.</sub>
</p>


### 5.6 Results summary

| Test | Key evidence | Result |
| --- | --- | --- |
| Load distribution | Figures 46 to 49 | Two instances in two AZs; 499 / 501 split over 1000 requests |
| Instance termination | Figures 51 to 55 | Three failed requests (HTTP 000); replacement launched at 14:48:55 and serving from 14:50:06 |
| Application failure (Apache stopped) | Figures 57 to 62 | Seven HTTP 502 responses between 14:52:15 and 14:52:33, mixed with 200s from the healthy instance; ASG replaced the instance; 2 of 2 healthy at about 14:54 |
| Scale out | Figures 63 to 72 | Alarm at 15:17:44; desired capacity 2 to 4 at 15:17:54; 4 of 4 targets healthy by about 15:20 |
| Scale in | Figure 80 | 4 to 3 at 15:44:55 and 3 to 2 at 15:46:50 |
| AZ drill | Figures 73 to 84 | Capacity moved to `ap-south-2b`, then rebalanced to one instance per AZ after the subnet was restored |

---

## 6. Findings and observations

1. **Failover is fast but not instantaneous.** Terminating an instance abruptly produced three failed requests (HTTP 000, Figure 52). Stopping Apache produced seven HTTP 502 responses over about 18 seconds, interleaved with successful responses (Figures 57 and 58). The ALB needs two failed health checks before it stops sending traffic to a target, so a brief blip is expected. The system recovered without intervention, but this is not zero downtime.
2. **Instance IDs change between figures.** The ASG replaced instances several times while the work was in progress. The activity history (Figure 54) lists replacement cycles earlier in the session than the documented tests. Their cause is not recorded in the screenshots.
3. **Minimum capacity was 0 when the group was created (Figure 42).** For a highly available design the minimum should be 2, one per AZ, so scale-in can never remove the last servers. In the observed window the group settled at 2 (Figure 80), but a minimum of 0 does not guarantee that. This is the first change to make.
4. **The tag was entered as one tag.** Figure 44 shows `Project=ha-web` in the Key box and `Env=dev` in the Value box. The intent was two tags, `Project=ha-web` and `Env=dev`.
5. **Only HTTP is configured.** The browser shows "Not Secure" (Figure 46). A production version needs an HTTPS listener with an ACM certificate and an HTTP to HTTPS redirect.
6. **Detailed monitoring was enabled** (Figure 27), which gives one-minute CPU data. The scale-out alarm needs three one-minute datapoints, and capacity changed within about five minutes of starting the load. It carries a small extra charge.
7. **Scale-in is deliberately slower than scale-out.** The low-CPU alarm needs 15 minutes below 37.5 (Figure 72), which matches the scale-in times in Figure 80.
8. **A local tooling error appears once.** The first 1000-request run in Figure 49 printed a grep write error on the local terminal. It is not an AWS fault, and the re-run completed normally.

---

## 7. Security design

- **No public servers.** Instances live in private subnets with no public IPv4 address.
- **Chained security groups.** The server group allows port 80 only from the load balancer's group, and the load balancer's outbound rule allows only port 80 to the server group (Diagram 3).
- **No SSH.** No inbound port 22 and no key pair; administration uses Session Manager.
- **IMDSv2 only** on every instance.
- **Least-privilege role.** The instance role carries only `AmazonSSMManagedInstanceCore`.
- **Per-AZ egress.** Each AZ has its own NAT gateway and route table.

---

## 8. Cost and cleanup

**Running cost.** The main hourly charges are the two NAT gateways, the load balancer, public IPv4 addresses (the NAT gateways' Elastic IPs and the load balancer's addresses), and up to four `t3.micro` instances. Check current prices for `ap-south-2` in the AWS Pricing Calculator. Build, test and tear down within a day or two.

**Cleanup order.** Delete in this order, because AWS refuses to remove something that is still in use:

1. Auto Scaling group `ha-asg`
2. Load balancer `ha-alb`, then target group `ha-tg`
3. Launch template `ha-web-lt`
4. NAT gateways `ha-nat-a` and `ha-nat-b`, then release their Elastic IPs
5. Route tables, then detach and delete `ha-igw`
6. Subnets
7. Security groups: `ha-ec2-sg` first, then `ha-alb-sg`
8. VPC `ha-vpc`
9. IAM role `ha-ec2-role`, CloudWatch alarms and any other extras

Afterwards, confirm that the NAT gateways, Elastic IPs and load balancer lists are empty in the region.

---

## 9. Lessons learned and next steps

**Lessons**

- The launch template and the ELB health check are what make recovery automatic; a hand-built instance would not have been replaced.
- Referencing the load balancer's security group is more robust than allowing an IP range.
- Testing failures on purpose, rather than trusting the configuration, is what turned a diagram into evidence.
- Small details matter: the minimum capacity, the tag format and health-check timing all changed how the system behaved or how it could be read.

**Next steps**

- Set the ASG minimum to 2 and correct the tags.
- Add HTTPS with ACM and a Route 53 record, then redirect HTTP to HTTPS.
- Add CloudWatch alarms with SNS email notifications for unhealthy hosts, 5XX errors and lost capacity.
- Rebuild the stack in Terraform with remote state and a pull-request plan check.
- Bake an AMI so servers start faster, and use instance refresh for rolling updates.
- Add AWS WAF to the load balancer and an RDS Multi-AZ database tier.