package main

import (
	"context"
	"errors"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/credentials/stscreds"
	"github.com/aws/aws-sdk-go-v2/service/sts"
)

var irsaRolePattern = regexp.MustCompile(`^arn:aws:iam::([0-9]{12}):role/([A-Za-z0-9+=,.@_/-]+)$`)
var irsaSessionPattern = regexp.MustCompile(`^[A-Za-z0-9+=,.@_-]{2,64}$`)
var irsaRegionPattern = regexp.MustCompile(`^[a-z]{2}(-[a-z]+)+-[0-9]+$`)

const irsaTokenPath = "/var/run/secrets/eks.amazonaws.com/serviceaccount/token"

func validateIRSAEnvironment(expected string, getenv func(string) string) error {
	match := irsaRolePattern.FindStringSubmatch(expected)
	if match == nil || strings.HasSuffix(expected, "/") {
		return errors.New("invalid expected IAM role ARN")
	}
	if getenv("AWS_ROLE_ARN") != expected || getenv("AWS_WEB_IDENTITY_TOKEN_FILE") != irsaTokenPath {
		return errors.New("expected EKS web identity injection missing")
	}
	if !irsaRegionPattern.MatchString(getenv("AWS_REGION")) || getenv("AWS_EC2_METADATA_DISABLED") != "true" {
		return errors.New("expected EKS region and disabled metadata lookup required")
	}
	for _, key := range []string{"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN", "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "AWS_CONTAINER_CREDENTIALS_FULL_URI"} {
		if getenv(key) != "" {
			return errors.New("unexpected alternate AWS credentials")
		}
	}
	return nil
}

func verifyIRSACaller(expected, account, arn string) error {
	match := irsaRolePattern.FindStringSubmatch(expected)
	if match == nil || account != match[1] {
		return errors.New("unexpected STS caller account")
	}
	parts := strings.Split(match[2], "/")
	roleName := parts[len(parts)-1]
	prefix := "arn:aws:sts::" + account + ":assumed-role/" + roleName + "/"
	if roleName == "" || !strings.HasPrefix(arn, prefix) || !irsaSessionPattern.MatchString(strings.TrimPrefix(arn, prefix)) {
		return errors.New("unexpected STS assumed role")
	}
	return nil
}

type irsaCaller func(context.Context, string, string) (*sts.GetCallerIdentityOutput, error)

func checkIRSA(ctx context.Context, expected string, getenv func(string) string, caller irsaCaller) error {
	if err := validateIRSAEnvironment(expected, getenv); err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	identity, err := caller(ctx, expected, getenv("AWS_REGION"))
	if err != nil || identity == nil {
		return errors.New("STS web identity verification failed")
	}
	return verifyIRSACaller(expected, aws.ToString(identity.Account), aws.ToString(identity.Arn))
}

func getWebIdentityCaller(ctx context.Context, role, region string) (*sts.GetCallerIdentityOutput, error) {
	// Use the injected web identity explicitly, not the default credential chain.
	// No token contents, credential values or AWS error bodies are logged.
	cfg := aws.Config{Region: region, Credentials: aws.AnonymousCredentials{}, RetryMaxAttempts: 2}
	provider := stscreds.NewWebIdentityRoleProvider(sts.NewFromConfig(cfg), role, stscreds.IdentityTokenFile(irsaTokenPath))
	cfg.Credentials = aws.NewCredentialsCache(provider)
	return sts.NewFromConfig(cfg).GetCallerIdentity(ctx, &sts.GetCallerIdentityInput{})
}

func runIRSAIdentityCheck(ctx context.Context, expected string) error {
	return checkIRSA(ctx, expected, os.Getenv, getWebIdentityCaller)
}
