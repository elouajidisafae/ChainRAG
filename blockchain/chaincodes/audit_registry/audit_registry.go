package main

import (
	"encoding/json"
	"fmt"
	"log"
	"os"
	"regexp"

	"github.com/hyperledger/fabric-chaincode-go/shim"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

var digestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

var queryIDPattern = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

type QueryAnchor struct {
	QueryID     string `json:"query_id"`
	WorkspaceID string `json:"workspace_id"`
	LogSHA256   string `json:"log_sha256"`
	TxID        string `json:"tx_id"`
	AnchoredBy  string `json:"anchored_by,omitempty" metadata:",optional"`
}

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

func requireAuditor(ctx contractapi.TransactionContextInterface, workspaceID, auditorID string) error {
	msp, err := ctx.GetClientIdentity().GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return fmt.Errorf("the Org1 gateway must submit the anchor")
	}
	var workspace struct {
		IsActive bool `json:"is_active"`
	}
	if err := lookup(ctx, "workspace_governance", &workspace, "GetWorkspace", workspaceID); err != nil || !workspace.IsActive {
		return fmt.Errorf("active workspace required")
	}
	var member struct {
		Role   string `json:"role"`
		Status string `json:"status"`
	}
	if err := lookup(ctx, "workspace_governance", &member, "GetMember", workspaceID, auditorID); err != nil ||
		member.Role != "Auditor" || member.Status != "ACTIVE" {
		return fmt.Errorf("active Auditor membership required")
	}
	return nil
}

func (s *AuditRegistry) AnchorAttestation(ctx contractapi.TransactionContextInterface, digest, workspaceID, docID, version, auditorID string) (*Anchor, error) {
	if err := requireAuditor(ctx, workspaceID, auditorID); err != nil {
		return nil, err
	}
	if !digestPattern.MatchString(digest) {
		return nil, fmt.Errorf("invalid attestation SHA-256")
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

func (s *AuditRegistry) AnchorQueryLog(ctx contractapi.TransactionContextInterface, queryID, workspaceID, digest, auditorID string) (*QueryAnchor, error) {
	if err := requireAuditor(ctx, workspaceID, auditorID); err != nil {
		return nil, err
	}
	return s.anchorQueryLog(ctx, queryID, workspaceID, digest, auditorID)
}

func (s *AuditRegistry) AnchorApplicationQueryLog(ctx contractapi.TransactionContextInterface, queryID, workspaceID, digest string) (*QueryAnchor, error) {
	msp, err := ctx.GetClientIdentity().GetMSPID()
	cert, certErr := ctx.GetClientIdentity().GetX509Certificate()
	if err != nil || msp != "Org1MSP" || certErr != nil || cert == nil ||
		cert.Subject.CommonName != "User1@org1.example.com" {
		return nil, fmt.Errorf("dedicated query anchor identity required")
	}
	var workspace struct {
		IsActive bool `json:"is_active"`
	}
	if err := lookup(ctx, "workspace_governance", &workspace, "GetWorkspace", workspaceID); err != nil || !workspace.IsActive {
		return nil, fmt.Errorf("active workspace required")
	}
	return s.anchorQueryLog(ctx, queryID, workspaceID, digest, "chainrag-query-anchor")
}

func (s *AuditRegistry) anchorQueryLog(ctx contractapi.TransactionContextInterface, queryID, workspaceID, digest, actor string) (*QueryAnchor, error) {
	if !digestPattern.MatchString(digest) {
		return nil, fmt.Errorf("invalid query log SHA-256")
	}
	previous, err := s.GetQueryAnchor(ctx, queryID)
	if err != nil {
		return nil, err
	}
	if previous != nil {
		if previous.WorkspaceID != workspaceID || previous.LogSHA256 != digest {
			return nil, fmt.Errorf("query log already anchored with different evidence")
		}
		return previous, nil
	}
	anchor := &QueryAnchor{QueryID: queryID, WorkspaceID: workspaceID, LogSHA256: digest, TxID: ctx.GetStub().GetTxID(), AnchoredBy: actor}
	data, err := json.Marshal(anchor)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState("QUERY_AUDIT_"+queryID, data); err != nil {
		return nil, err
	}
	return anchor, nil
}

func (s *AuditRegistry) GetQueryAnchor(ctx contractapi.TransactionContextInterface, queryID string) (*QueryAnchor, error) {
	if !queryIDPattern.MatchString(queryID) {
		return nil, fmt.Errorf("invalid query ID")
	}
	data, err := ctx.GetStub().GetState("QUERY_AUDIT_" + queryID)
	if err != nil || data == nil {
		return nil, err
	}
	var anchor QueryAnchor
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
	start := cc.Start
	if address := os.Getenv("CHAINRAG_CHAINCODE_ADDRESS"); address != "" {
		server := &shim.ChaincodeServer{
			CCID: os.Getenv("CHAINRAG_CHAINCODE_ID"), Address: address,
			CC: cc, TLSProps: shim.TLSProperties{Disabled: true},
		}
		start = server.Start
	}
	if err := start(); err != nil {
		log.Fatal(err)
	}
}

type CaseEventAnchor struct {
	EventID     string `json:"event_id"`
	WorkspaceID string `json:"workspace_id"`
	CaseID      string `json:"case_id"`
	SHA256      string `json:"event_sha256"`
	TxID        string `json:"tx_id"`
}

func (s *AuditRegistry) AnchorCaseEvent(ctx contractapi.TransactionContextInterface, eventID, workspaceID, caseID, digest string) (*CaseEventAnchor, error) {
	msp, err := ctx.GetClientIdentity().GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return nil, fmt.Errorf("Org1 administrator required")
	}
	cert, err := ctx.GetClientIdentity().GetX509Certificate()
	if err != nil || cert == nil {
		return nil, fmt.Errorf("Org1 administrator required")
	}
	admin := false
	for _, ou := range cert.Subject.OrganizationalUnit {
		if ou == "admin" {
			admin = true
		}
	}
	if !admin || !queryIDPattern.MatchString(caseID) || workspaceID == "" || !digestPattern.MatchString(digest) {
		return nil, fmt.Errorf("invalid case anchor")
	}
	previous, err := s.GetCaseEventAnchor(ctx, eventID)
	if err != nil {
		return nil, err
	}
	if previous != nil {
		if previous.WorkspaceID != workspaceID || previous.CaseID != caseID || previous.SHA256 != digest {
			return nil, fmt.Errorf("case event already anchored with different evidence")
		}
		return previous, nil
	}
	anchor := &CaseEventAnchor{eventID, workspaceID, caseID, digest, ctx.GetStub().GetTxID()}
	data, err := json.Marshal(anchor)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState("CASE_EVENT_"+eventID, data); err != nil {
		return nil, err
	}
	index, err := ctx.GetStub().CreateCompositeKey("case_event_index", []string{workspaceID, caseID, eventID})
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState(index, data); err != nil {
		return nil, err
	}
	return anchor, nil
}

func (s *AuditRegistry) GetCaseEventAnchor(ctx contractapi.TransactionContextInterface, eventID string) (*CaseEventAnchor, error) {
	if !queryIDPattern.MatchString(eventID) {
		return nil, fmt.Errorf("invalid event ID")
	}
	data, err := ctx.GetStub().GetState("CASE_EVENT_" + eventID)
	if err != nil || data == nil {
		return nil, err
	}
	var anchor CaseEventAnchor
	if err := json.Unmarshal(data, &anchor); err != nil {
		return nil, err
	}
	return &anchor, nil
}

func (s *AuditRegistry) ListCaseEventAnchors(ctx contractapi.TransactionContextInterface, workspaceID, caseID string) ([]CaseEventAnchor, error) {
	iter, err := ctx.GetStub().GetStateByPartialCompositeKey("case_event_index", []string{workspaceID, caseID})
	if err != nil {
		return nil, err
	}
	defer iter.Close()
	anchors := make([]CaseEventAnchor, 0)
	for iter.HasNext() {
		item, err := iter.Next()
		if err != nil {
			return nil, err
		}
		var anchor CaseEventAnchor
		if err := json.Unmarshal(item.Value, &anchor); err != nil {
			return nil, err
		}
		anchors = append(anchors, anchor)
	}
	return anchors, nil
}
