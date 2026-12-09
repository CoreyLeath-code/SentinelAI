package main

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sts"
)

const fixtureRole = "arn:aws:iam::123456789012:role/team/sentinel-worker"
const fixtureCaller = "arn:aws:sts::123456789012:assumed-role/sentinel-worker/test-session"

func irsaFixture() map[string]string {
	return map[string]string{
		"AWS_ROLE_ARN": fixtureRole,
		"AWS_WEB_IDENTITY_TOKEN_FILE": irsaTokenPath,
		"AWS_REGION": "us-east-1",
		"AWS_EC2_METADATA_DISABLED": "true",
	}
}

func TestIRSAIdentityOffline(t *testing.T) {
	env := irsaFixture()
	getenv := func(key string) string { return env[key] }
	calls := 0
	caller := func(ctx context.Context, role, region string) (*sts.GetCallerIdentityOutput, error) {
		calls++
		deadline, ok := ctx.Deadline()
		if !ok || time.Until(deadline) > 30*time.Second || role != fixtureRole || region != "us-east-1" {
			t.Fatal("unexpected identity request")
		}
		return &sts.GetCallerIdentityOutput{Account: aws.String("123456789012"), Arn: aws.String(fixtureCaller)}, nil
	}
	if err := checkIRSA(context.Background(), fixtureRole, getenv, caller); err != nil || calls != 1 {
		t.Fatalf("valid injected identity rejected: %v", err)
	}
	for key, value := range map[string]string{
		"AWS_ROLE_ARN": "foreign", "AWS_WEB_IDENTITY_TOKEN_FILE": "/tmp/token",
		"AWS_REGION": "", "AWS_EC2_METADATA_DISABLED": "false",
		"AWS_ACCESS_KEY_ID": "fixture", "AWS_CONTAINER_CREDENTIALS_FULL_URI": "fixture",
	} {
		bad := irsaFixture()
		bad[key] = value
		if err := checkIRSA(context.Background(), fixtureRole, func(k string) string { return bad[k] }, caller); err == nil {
			t.Fatalf("invalid identity configuration accepted: %s", key)
		}
	}
	if calls != 1 {
		t.Fatal("invalid configuration reached STS")
	}
	if err := validateIRSAEnvironment("invalid", getenv); err == nil {
		t.Fatal("invalid role accepted")
	}
}

func TestIRSACallerRejection(t *testing.T) {
	for _, arn := range []string{
		"arn:aws:iam::123456789012:user/test",
		"arn:aws:sts::123456789012:assumed-role/other/test-session",
		"arn:aws:sts::123456789012:assumed-role/sentinel-worker/",
		"arn:aws:sts::999999999999:assumed-role/sentinel-worker/test-session",
	} {
		if verifyIRSACaller(fixtureRole, "123456789012", arn) == nil {
			t.Fatalf("wrong caller accepted: %s", arn)
		}
	}
	if verifyIRSACaller(fixtureRole, "999999999999", fixtureCaller) == nil {
		t.Fatal("wrong account accepted")
	}
	env := irsaFixture()
	err := checkIRSA(context.Background(), fixtureRole, func(k string) string { return env[k] },
		func(context.Context, string, string) (*sts.GetCallerIdentityOutput, error) {
			return nil, errors.New("sensitive fixture")
		})
	if err == nil || strings.Contains(err.Error(), "sensitive fixture") {
		t.Fatal("STS error not sanitized")
	}
	if err := runIngestion(context.Background(), []string{"irsa-identity-check"}); err == nil {
		t.Fatal("missing expected role accepted")
	}
	t.Setenv("AWS_ROLE_ARN", "")
	if err := runIngestion(context.Background(), []string{"irsa-identity-check", fixtureRole}); err == nil {
		t.Fatal("missing injected role accepted")
	}
}
