package main

import (
	"encoding/json"
	"fmt"
	"regexp"
	"time"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

var reportCID = regexp.MustCompile("^[a-zA-Z0-9]{32,128}$")

type ReportAnchor struct {
	ReportID     string   `json:"report_id"`
	WorkspaceIDs []string `json:"workspace_ids"`
	AuditorID    string   `json:"auditor_id"`
	CID          string   `json:"cid"`
	SHA256       string   `json:"sha256"`
	KeyID        string   `json:"key_id"`
	RecordedAt   string   `json:"recorded_at"`
	TxID         string   `json:"tx_id"`
}

func (s *AuditRegistry) AnchorReport(ctx contractapi.TransactionContextInterface, id, auditor, scopes, cid, digest, keyID string) (*ReportAnchor, error) {
	var workspaces []string
	if !queryIDPattern.MatchString(id) || !reportCID.MatchString(cid) ||
		!digestPattern.MatchString(digest) || !digestPattern.MatchString(keyID) ||
		json.Unmarshal([]byte(scopes), &workspaces) != nil || len(workspaces) == 0 || len(workspaces) > 100 {
		return nil, fmt.Errorf("invalid audit report anchor")
	}
	for i, workspace := range workspaces {
		if workspace == "" || (i > 0 && workspaces[i-1] >= workspace) {
			return nil, fmt.Errorf("workspace scope must be sorted and unique")
		}
		if err := requireAuditor(ctx, workspace, auditor); err != nil {
			return nil, err
		}
	}
	previous, err := s.GetReport(ctx, id)
	if err != nil {
		return nil, err
	}
	if previous != nil {
		previousScopes, _ := json.Marshal(previous.WorkspaceIDs)
		nextScopes, _ := json.Marshal(workspaces)
		if previous.AuditorID != auditor || previous.CID != cid || previous.SHA256 != digest ||
			previous.KeyID != keyID || string(previousScopes) != string(nextScopes) {
			return nil, fmt.Errorf("report identifier is already in use")
		}
		return previous, nil
	}
	timestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return nil, err
	}
	index, err := ctx.GetStub().CreateCompositeKey("auditReportByAuditor", []string{auditor, id})
	if err != nil {
		return nil, err
	}
	anchor := &ReportAnchor{id, workspaces, auditor, cid, digest, keyID,
		time.Unix(timestamp.Seconds, int64(timestamp.Nanos)).UTC().Format(time.RFC3339Nano), ctx.GetStub().GetTxID()}
	data, err := json.Marshal(anchor)
	if err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState("AUDIT_REPORT_"+id, data); err != nil {
		return nil, err
	}
	if err := ctx.GetStub().PutState(index, data); err != nil {
		return nil, err
	}
	return anchor, nil
}

func (s *AuditRegistry) GetReport(ctx contractapi.TransactionContextInterface, id string) (*ReportAnchor, error) {
	if !queryIDPattern.MatchString(id) {
		return nil, fmt.Errorf("invalid report identifier")
	}
	data, err := ctx.GetStub().GetState("AUDIT_REPORT_" + id)
	if err != nil || data == nil {
		return nil, err
	}
	var anchor ReportAnchor
	err = json.Unmarshal(data, &anchor)
	return &anchor, err
}

func (s *AuditRegistry) ListReports(ctx contractapi.TransactionContextInterface, auditor string) ([]ReportAnchor, error) {
	entries, err := ctx.GetStub().GetStateByPartialCompositeKey("auditReportByAuditor", []string{auditor})
	if err != nil {
		return nil, err
	}
	defer entries.Close()
	reports := []ReportAnchor{}
	for entries.HasNext() {
		entry, err := entries.Next()
		if err != nil {
			return nil, err
		}
		var anchor ReportAnchor
		if err := json.Unmarshal(entry.Value, &anchor); err != nil {
			return nil, err
		}
		reports = append(reports, anchor)
	}
	return reports, nil
}
