package main

import (
	"encoding/json"
	"fmt"
	"log"
	"regexp"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

var digestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

type AuditRegistry struct {
	contractapi.Contract
}

type Anchor struct {
	AttestationSHA256 string `json:"attestation_sha256"`
	WorkspaceID       string `json:"workspace_id"`
	DocumentID        string `json:"doc_id"`
	Version           string `json:"version"`
	AuditorID         string `json:"auditor_id"`
	TxID              string `json:"tx_id"`
}

func lookup(ctx contractapi.TransactionContextInterface, chaincode string, fields any, args ...string) error {
	input := make([][]byte, len(args))
	for i, arg := range args {
		input[i] = []byte(arg)
	}
	response := ctx.GetStub().InvokeChaincode(chaincode, input, "")
	if response.Status != 200 {
		return fmt.Errorf("%s lookup failed: %s", chaincode, response.Message)
	}
	return json.Unmarshal(response.Payload, fields)
}

func (s *AuditRegistry) AnchorAttestation(ctx contractapi.TransactionContextInterface, digest, workspaceID, docID, version, auditorID string) (*Anchor, error) {
	msp, err := ctx.GetClientIdentity().GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return nil, fmt.Errorf("the Org1 gateway must submit the attestation")
	}
	if !digestPattern.MatchString(digest) {
		return nil, fmt.Errorf("invalid attestation SHA-256")
	}
	var workspace struct {
		IsActive bool `json:"is_active"`
	}
	if err := lookup(ctx, "workspace_governance", &workspace, "GetWorkspace", workspaceID); err != nil || !workspace.IsActive {
		return nil, fmt.Errorf("active workspace required")
	}
	var member struct {
		Role   string `json:"role"`
		Status string `json:"status"`
	}
	if err := lookup(ctx, "workspace_governance", &member, "GetMember", workspaceID, auditorID); err != nil ||
		member.Role != "Auditor" || member.Status != "ACTIVE" {
		return nil, fmt.Errorf("active Auditor membership required")
	}
	var document struct {
		WorkspaceID string `json:"workspace_id"`
		ID          string `json:"doc_id"`
		Version     string `json:"version"`
	}
	if err := lookup(ctx, "document_registry", &document, "GetDocumentVersion", docID, version); err != nil ||
		document.WorkspaceID != workspaceID || document.ID != docID || document.Version != version {
		return nil, fmt.Errorf("version not found in the requested workspace")
	}
	previous, err := s.GetAnchor(ctx, digest)
	if err != nil {
		return nil, err
	}
	if previous != nil {
		if previous.WorkspaceID != workspaceID || previous.DocumentID != docID ||
			previous.Version != version || previous.AuditorID != auditorID {
			return nil, fmt.Errorf("attestation digest is already bound to a different scope")
		}
		return previous, nil
	}

	anchor := &Anchor{digest, workspaceID, docID, version, auditorID, ctx.GetStub().GetTxID()}
	data, err := json.Marshal(anchor)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState("AUDIT_"+digest, data); err != nil {
		return nil, err
	}
	return anchor, nil
}

func (s *AuditRegistry) GetAnchor(ctx contractapi.TransactionContextInterface, digest string) (*Anchor, error) {
	if !digestPattern.MatchString(digest) {
		return nil, fmt.Errorf("invalid attestation SHA-256")
	}
	data, err := ctx.GetStub().GetState("AUDIT_" + digest)
	if err != nil || data == nil {
		return nil, err
	}
	var anchor Anchor
	if err := json.Unmarshal(data, &anchor); err != nil {
		return nil, err
	}
	return &anchor, nil
}

func main() {
	cc, err := contractapi.NewChaincode(&AuditRegistry{})
	if err != nil {
		log.Fatal(err)
	}
	if err := cc.Start(); err != nil {
		log.Fatal(err)
	}
}
