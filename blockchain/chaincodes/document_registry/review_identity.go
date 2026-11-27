package main

import (
	"encoding/json"
	"fmt"

	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

// EnableCertifiedReviews opts a workspace into certificate-bound decisions.
func (s *SmartContract) EnableCertifiedReviews(ctx contractapi.TransactionContextInterface, workspaceID string) error {
	identity := ctx.GetClientIdentity()
	msp, err := identity.GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return fmt.Errorf("Org1 administrator required")
	}
	cert, err := identity.GetX509Certificate()
	if err != nil || cert == nil {
		return fmt.Errorf("Org1 administrator certificate required")
	}
	isAdmin := false
	for _, ou := range cert.Subject.OrganizationalUnit {
		if ou == "admin" {
			isAdmin = true
			break
		}
	}
	if !isAdmin {
		return fmt.Errorf("Org1 administrator certificate required")
	}
	var workspace struct {
		IsActive bool `json:"is_active"`
	}
	if err := reviewLookup(ctx, &workspace, "GetWorkspace", workspaceID); err != nil || !workspace.IsActive {
		return fmt.Errorf("active workspace required")
	}
	key, err := ctx.GetStub().CreateCompositeKey("certified_reviews", []string{workspaceID})
	if err != nil {
		return err
	}
	return ctx.GetStub().PutState(key, []byte("enabled"))
}

func reviewLookup(ctx contractapi.TransactionContextInterface, result any, args ...string) error {
	input := make([][]byte, len(args))
	for i, arg := range args {
		input[i] = []byte(arg)
	}
	response := ctx.GetStub().InvokeChaincode("workspace_governance", input, "")
	if response.Status != 200 {
		return fmt.Errorf("workspace governance lookup failed")
	}
	return json.Unmarshal(response.Payload, result)
}

func requireReviewIdentity(ctx contractapi.TransactionContextInterface, workspaceID, validatorID string) error {
	key, err := ctx.GetStub().CreateCompositeKey("certified_reviews", []string{workspaceID})
	if err != nil {
		return err
	}
	required, err := ctx.GetStub().GetState(key)
	if err != nil {
		return err
	}
	// Workspaces explicitly enable enforcement after provisioning their reviewers.
	if required == nil {
		return nil
	}
	identity := ctx.GetClientIdentity()
	msp, err := identity.GetMSPID()
	if err != nil || msp != "Org1MSP" {
		return fmt.Errorf("Org1 reviewer identity required")
	}
	userID, found, err := identity.GetAttributeValue("app_user_id")
	if err != nil || !found || userID == "" || userID != validatorID {
		return fmt.Errorf("reviewer must match the certified app_user_id")
	}
	var workspace struct {
		IsActive bool `json:"is_active"`
	}
	if err := reviewLookup(ctx, &workspace, "GetWorkspace", workspaceID); err != nil || !workspace.IsActive {
		return fmt.Errorf("active workspace required")
	}
	var member struct {
		Role   string `json:"role"`
		Status string `json:"status"`
	}
	if err := reviewLookup(ctx, &member, "GetMember", workspaceID, userID); err != nil ||
		member.Role != "Workspace Manager" || member.Status != "ACTIVE" {
		return fmt.Errorf("active Workspace Manager membership required")
	}
	return nil
}
