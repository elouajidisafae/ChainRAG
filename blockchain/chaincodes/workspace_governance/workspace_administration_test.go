package main

import (
	"crypto/x509"
	"crypto/x509/pkix"
	"testing"

	"github.com/hyperledger/fabric-chaincode-go/pkg/cid"
	"github.com/hyperledger/fabric-chaincode-go/shimtest"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type workspaceIdentity struct {
	cid.ClientIdentity
	role string
}

func (workspaceIdentity) GetMSPID() (string, error) { return "Org1MSP", nil }

func (i workspaceIdentity) GetX509Certificate() (*x509.Certificate, error) {
	return &x509.Certificate{Subject: pkix.Name{OrganizationalUnit: []string{i.role}}}, nil
}

func TestAdminWorkspaceAssignments(t *testing.T) {
	cc := &SmartContract{}
	stub := shimtest.NewMockStub("workspace_governance", nil)
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	ctx.SetClientIdentity(workspaceIdentity{role: "admin"})
	run := func(id string, fn func() error) {
		t.Helper()
		stub.MockTransactionStart(id)
		defer stub.MockTransactionEnd(id)
		if err := fn(); err != nil {
			t.Fatal(err)
		}
	}
	run("create", func() error { return cc.CreateWorkspace(ctx, "WS", "Workspace", "manager") })
	ctx.SetClientIdentity(workspaceIdentity{role: "client"})
	if err := cc.SetWorkspaceAuditor(ctx, "WS", "auditor", true); err == nil {
		t.Fatal("non-admin could grant auditing")
	}
	ctx.SetClientIdentity(workspaceIdentity{role: "admin"})
	run("grant", func() error {
		return cc.ChangeWorkspaceRole(ctx, "WS", "sysadmin", "auditor", "GRANT_AUDITOR", "Auditor", "AUDIT_MANDATE")
	})
	if err := cc.ReplaceWorkspaceManager(ctx, "WS", "auditor"); err == nil {
		t.Fatal("replaced a current auditor role")
	}
	run("remove", func() error { return cc.SetWorkspaceAuditor(ctx, "WS", "auditor", false) })
	run("replace", func() error { return cc.ReplaceWorkspaceManager(ctx, "WS", "next") })
	owner, err := cc.GetWorkspace(ctx, "WS")
	if err != nil || owner.OwnerID != "next" {
		t.Fatalf("owner: %v %v", owner, err)
	}
	events, err := cc.ListRoleHistory(ctx, "WS")
	if err != nil || len(events) != 5 {
		t.Fatalf("role history: %v %v", events, err)
	}
	replacement := 0
	for _, event := range events {
		switch event.TxID {
		case "grant":
			if event.ActorID != "sysadmin" || event.Previous != "" || event.Current != "Auditor" || event.Reason != "AUDIT_MANDATE" {
				t.Fatalf("invalid grant event: %+v", event)
			}
		case "replace":
			replacement++
		}
	}
	if replacement != 2 {
		t.Fatal("manager replacement did not capture both changes under the same transaction")
	}

	for _, user := range []string{"manager", "auditor"} {
		member, err := cc.GetMember(ctx, "WS", user)
		if err != nil || member.Status != "REVOKED" {
			t.Fatalf("%s: %v %v", user, member, err)
		}
	}
}

func TestGlobalAuditorIncludesFutureWorkspacesAndRevokesLegacyAudit(t *testing.T) {
	cc := &SmartContract{}
	stub := shimtest.NewMockStub("workspace_governance", nil)
	ctx := &contractapi.TransactionContext{}
	ctx.SetStub(stub)
	ctx.SetClientIdentity(workspaceIdentity{role: "admin"})
	run := func(id string, fn func() error) {
		t.Helper()
		stub.MockTransactionStart(id)
		defer stub.MockTransactionEnd(id)
		if err := fn(); err != nil {
			t.Fatal(err)
		}
	}

	run("create", func() error { return cc.CreateWorkspace(ctx, "WS1", "One", "manager") })
	run("legacy", func() error { return cc.AddMember(ctx, "WS1", "audit", "Auditor") })
	run("grant", func() error { return cc.SetGlobalAuditor(ctx, "admin", "audit", "AUDIT_MANDATE", true) })
	run("future", func() error { return cc.CreateWorkspace(ctx, "WS2", "Two", "manager") })
	rows, err := cc.ListUserWorkspaces(ctx, "audit")
	if err != nil || len(rows) != 2 || rows[1].Role != "Auditor" {
		t.Fatalf("global audit workspaces: %v %v", rows, err)
	}
	member, err := cc.GetMember(ctx, "WS2", "audit")
	if err != nil || member.Status != "ACTIVE" || member.Role != "Auditor" {
		t.Fatalf("membership available to audit_registry: %v %v", member, err)
	}
	allowed, err := cc.CheckPermission(ctx, "WS2", "audit", "End User")
	if err != nil || allowed {
		t.Fatalf("auditor inherited chat access: %v %v", allowed, err)
	}
	if err := cc.SetGlobalAuditor(ctx, "admin", "manager", "AUDIT_MANDATE", true); err == nil {
		t.Fatal("operational account accepted as global auditor")
	}
	if err := cc.AddMember(ctx, "WS2", "audit", "End User"); err == nil {
		t.Fatal("global auditor assigned chat access")
	}
	run("remove", func() error { return cc.SetGlobalAuditor(ctx, "admin", "audit", "ACCESS_REVIEW", false) })
	rows, err = cc.ListUserWorkspaces(ctx, "audit")
	if err != nil || len(rows) != 0 {
		t.Fatalf("revocation left audit access: %v %v", rows, err)
	}
	member, err = cc.GetMember(ctx, "WS1", "audit")
	if err != nil || member.Status != "REVOKED" {
		t.Fatalf("revocation left legacy audit access: %v %v", member, err)
	}
	directory, err := cc.ListWorkspaceMembers(ctx, "WS1")
	if err != nil || len(directory.Members) != 1 {
		t.Fatalf("the obsolete workspace assignment should not appear: %v %v", directory, err)
	}
	events, err := cc.ListRoleHistory(ctx, globalAuditScope)
	if err != nil || len(events) != 2 {
		t.Fatalf("role history: %v %v", events, err)
	}
}
