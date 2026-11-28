package main

import (
	"crypto/x509"
	"crypto/x509/pkix"
	"strings"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type caseSigner struct{ client }

func (caseSigner) GetX509Certificate() (*x509.Certificate, error) {
	return &x509.Certificate{Subject: pkix.Name{OrganizationalUnit: []string{"admin"}}}, nil
}

func TestCaseAnchorIsImmutableAndDiscoverable(t *testing.T) {
	cc := &AuditRegistry{}
	stub := shimtest.NewMockStub("audit_registry", nil)
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	ctx.SetClientIdentity(caseSigner{})
	id := "093748c1-58e6-4fb7-a47c-b644a618b4e5"
	caseID := "986a833e-5672-498f-b50e-f706be21ed16"
	hash := strings.Repeat("a", 64)
	stub.MockTransactionStart("first")
	anchor, err := cc.AnchorCaseEvent(ctx, id, "WS", caseID, hash)
	stub.MockTransactionEnd("first")
	if err != nil || anchor.TxID != "first" {
		t.Fatalf("anchor: %v %v", anchor, err)
	}
	retry, err := cc.AnchorCaseEvent(ctx, id, "WS", caseID, hash)
	if err != nil || retry.TxID != "first" {
		t.Fatalf("retry: %v %v", retry, err)
	}
	if _, err := cc.AnchorCaseEvent(ctx, id, "WS", caseID, strings.Repeat("b", 64)); err == nil {
		t.Fatal("anchored hash was overwritten")
	}
	list, err := cc.ListCaseEventAnchors(ctx, "WS", caseID)
	if err != nil || len(list) != 1 || list[0].SHA256 != hash {
		t.Fatalf("list: %v %v", list, err)
	}
}
