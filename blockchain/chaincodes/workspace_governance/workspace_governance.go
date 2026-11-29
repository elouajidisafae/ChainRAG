package main

import (
	"encoding/json"
	"fmt"
	"os"
	"time"

	"github.com/hyperledger/fabric-chaincode-go/shim"
	"github.com/hyperledger/fabric-contract-api-go/contractapi"
)

type SmartContract struct {
	contractapi.Contract
}

type Workspace struct {
	WorkspaceID string `json:"workspace_id"`
	Name        string `json:"name"`
	OwnerID     string `json:"owner_id"`
	CreatedAt   string `json:"created_at"`
	IsActive    bool   `json:"is_active"`
}

type MemberRole struct {
	WorkspaceID string `json:"workspace_id"`
	UserID      string `json:"user_id"`
	Role        string `json:"role"` // System Administrator | Workspace Manager | Document Manager | End User | Auditor
	AssignedAt  string `json:"assigned_at"`
	Status      string `json:"status"` // ACTIVE | REVOKED
}

type WorkspaceAccess struct {
	WorkspaceID string `json:"workspace_id"`
	Name        string `json:"name"`
	Role        string `json:"role"`
}

func (s *SmartContract) ListWorkspaces(ctx contractapi.TransactionContextInterface) ([]Workspace, error) {
	workspaces, err := ctx.GetStub().GetStateByRange("WORKSPACE_", "WORKSPACE\x60")
	if err != nil {
		return nil, err
	}
	defer workspaces.Close()

	result := make([]Workspace, 0)
	for workspaces.HasNext() {
		entry, err := workspaces.Next()
		if err != nil {
			return nil, err
		}
		var workspace Workspace
		if err := json.Unmarshal(entry.Value, &workspace); err != nil {
			return nil, err
		}
		result = append(result, workspace)
	}
	return result, nil
}

func (s *SmartContract) ListUserWorkspaces(ctx contractapi.TransactionContextInterface, userID string) ([]WorkspaceAccess, error) {
	workspaces, err := s.ListWorkspaces(ctx)
	if err != nil {
		return nil, err
	}
	global, err := s.globalAuditor(ctx, userID)
	if err != nil {
		return nil, err
	}
	result := make([]WorkspaceAccess, 0)
	for _, workspace := range workspaces {
		if !workspace.IsActive {
			continue
		}
		if global != nil && global.Status == "ACTIVE" {
			result = append(result, WorkspaceAccess{WorkspaceID: workspace.WorkspaceID, Name: workspace.Name, Role: "Auditor"})
			continue
		}
		member, err := s.readMember(ctx, workspace.WorkspaceID, userID)
		if err != nil {
			return nil, err
		}
		if member != nil && member.Status == "ACTIVE" && (global == nil || member.Role != "Auditor") {
			result = append(result, WorkspaceAccess{WorkspaceID: workspace.WorkspaceID, Name: workspace.Name, Role: member.Role})
		}
	}
	return result, nil
}

func (s *SmartContract) CreateWorkspace(ctx contractapi.TransactionContextInterface, workspaceID string, name string, ownerID string) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	return s.createWorkspace(ctx, workspaceID, name, ownerID, "")
}

func (s *SmartContract) createWorkspace(ctx contractapi.TransactionContextInterface, workspaceID, name, ownerID, actor string) error {
	auditor, auditErr := s.globalAuditor(ctx, ownerID)
	if auditErr != nil {
		return auditErr
	}
	if auditor != nil && auditor.Status == "ACTIVE" {
		return fmt.Errorf("a global auditor cannot manage a workspace")
	}
	wsKey := fmt.Sprintf("WORKSPACE_%s", workspaceID)
	existsBytes, err := ctx.GetStub().GetState(wsKey)
	if err != nil {
		return err
	}
	if existsBytes != nil {
		return fmt.Errorf("le workspace %s existe deja", workspaceID)
	}

	txTimestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	formattedTime := time.Unix(txTimestamp.Seconds, int64(txTimestamp.Nanos)).UTC().Format(time.RFC3339)

	ws := Workspace{
		WorkspaceID: workspaceID,
		Name:        name,
		OwnerID:     ownerID,
		CreatedAt:   formattedTime,
		IsActive:    true,
	}

	wsJSON, err := json.Marshal(ws)
	if err != nil {
		return err
	}

	// Le créateur devient automatiquement Workspace Manager actif
	member := MemberRole{
		WorkspaceID: workspaceID,
		UserID:      ownerID,
		Role:        "Workspace Manager",
		AssignedAt:  formattedTime,
		Status:      "ACTIVE",
	}
	memberJSON, err := json.Marshal(member)
	if err != nil {
		return err
	}
	memberKey := fmt.Sprintf("MEMBER_%s_%s", workspaceID, ownerID)
	if err := ctx.GetStub().PutState(memberKey, memberJSON); err != nil {
		return err
	}

	if err := recordRoleChange(ctx, workspaceID, ownerID, actor, "", "Workspace Manager", "ONBOARDING"); err != nil {
		return err
	}
	return ctx.GetStub().PutState(wsKey, wsJSON)
}

type WorkspaceMembers struct {
	OwnerID string       `json:"owner_id"`
	Members []MemberRole `json:"members"`
}

func (s *SmartContract) ListWorkspaceMembers(ctx contractapi.TransactionContextInterface, workspaceID string) (*WorkspaceMembers, error) {
	workspace, err := s.GetWorkspace(ctx, workspaceID)
	if err != nil {
		return nil, err
	}
	prefix := "MEMBER_" + workspaceID
	entries, err := ctx.GetStub().GetStateByRange(prefix+"_", prefix+"\x60")
	if err != nil {
		return nil, err
	}
	defer entries.Close()

	result := &WorkspaceMembers{OwnerID: workspace.OwnerID, Members: make([]MemberRole, 0)}
	for entries.HasNext() {
		item, err := entries.Next()
		if err != nil {
			return nil, err
		}
		var member MemberRole
		if err := json.Unmarshal(item.Value, &member); err != nil {
			return nil, err
		}
		if member.WorkspaceID != workspaceID || item.Key != prefix+"_"+member.UserID {
			continue
		}
		if member.Role == "Auditor" {
			mandate, err := s.globalAuditor(ctx, member.UserID)
			if err != nil {
				return nil, err
			}
			if mandate != nil {
				continue
			}
		}
		result.Members = append(result.Members, member)
	}
	return result, nil
}

func (s *SmartContract) SetManagedMember(ctx contractapi.TransactionContextInterface, workspaceID, managerID, userID, role string) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	if role != "Document Manager" && role != "End User" {
		return fmt.Errorf("role non attribuable")
	}
	if err := s.checkManagedMember(ctx, workspaceID, managerID, userID); err != nil {
		return err
	}
	return s.addMember(ctx, workspaceID, userID, role, managerID, "LEGACY")
}

func (s *SmartContract) RemoveManagedMember(ctx contractapi.TransactionContextInterface, workspaceID, managerID, userID string) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	if err := s.checkManagedMember(ctx, workspaceID, managerID, userID); err != nil {
		return err
	}
	return s.revokeMember(ctx, workspaceID, userID, managerID, "LEGACY")
}

func (s *SmartContract) checkManagedMember(ctx contractapi.TransactionContextInterface, workspaceID, managerID, userID string) error {
	workspace, err := s.GetWorkspace(ctx, workspaceID)
	if err != nil {
		return err
	}
	manager, err := s.readMember(ctx, workspaceID, managerID)
	if err != nil {
		return err
	}
	if !workspace.IsActive || manager == nil || manager.Status != "ACTIVE" || manager.Role != "Workspace Manager" {
		return fmt.Errorf("responsable de workspace actif requis")
	}
	if userID == workspace.OwnerID || userID == managerID {
		return fmt.Errorf("le proprietaire et le responsable connecte ne peuvent pas etre modifies")
	}
	key := fmt.Sprintf("MEMBER_%s_%s", workspaceID, userID)
	data, err := ctx.GetStub().GetState(key)
	if err != nil {
		return err
	}
	if data != nil {
		member, err := s.readMember(ctx, workspaceID, userID)
		if err != nil {
			return err
		}
		if member == nil || (member.Status == "ACTIVE" && member.Role != "Document Manager" && member.Role != "End User") {
			return fmt.Errorf("ce membre ne peut pas etre modifie via cette transaction")
		}
	}
	return nil
}

func (s *SmartContract) AddMember(ctx contractapi.TransactionContextInterface, workspaceID string, userID string, role string) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	return s.addMember(ctx, workspaceID, userID, role, "", "LEGACY")
}

func (s *SmartContract) addMember(ctx contractapi.TransactionContextInterface, workspaceID, userID, role, actor, reason string) error {
	auditor, auditErr := s.globalAuditor(ctx, userID)
	if auditErr != nil {
		return auditErr
	}
	if auditor != nil && auditor.Status == "ACTIVE" {
		return fmt.Errorf("a global auditor cannot hold an operational workspace role")
	}
	validRoles := map[string]bool{
		"System Administrator": true,
		"Workspace Manager":    true,
		"Document Manager":     true,
		"End User":             true,
		"Auditor":              true,
	}
	if !validRoles[role] {
		return fmt.Errorf("role non reconnu: %s", role)
	}

	old, err := s.readMember(ctx, workspaceID, userID)
	if err != nil {
		return err
	}
	previous := ""
	if old != nil && old.Status == "ACTIVE" {
		previous = old.Role
	}
	if previous == role {
		return nil
	}
	if err := recordRoleChange(ctx, workspaceID, userID, actor, previous, role, reason); err != nil {
		return err
	}

	txTimestamp, err := ctx.GetStub().GetTxTimestamp()
	if err != nil {
		return err
	}
	formattedTime := time.Unix(txTimestamp.Seconds, int64(txTimestamp.Nanos)).UTC().Format(time.RFC3339)

	member := MemberRole{
		WorkspaceID: workspaceID,
		UserID:      userID,
		Role:        role,
		AssignedAt:  formattedTime,
		Status:      "ACTIVE",
	}

	memberJSON, err := json.Marshal(member)
	if err != nil {
		return err
	}

	memberKey := fmt.Sprintf("MEMBER_%s_%s", workspaceID, userID)
	return ctx.GetStub().PutState(memberKey, memberJSON)
}

func (s *SmartContract) RevokeMember(ctx contractapi.TransactionContextInterface, workspaceID string, userID string) error {
	if err := requireWorkspaceAdmin(ctx); err != nil {
		return err
	}
	return s.revokeMember(ctx, workspaceID, userID, "", "LEGACY")
}

func (s *SmartContract) revokeMember(ctx contractapi.TransactionContextInterface, workspaceID, userID, actor, reason string) error {
	memberKey := fmt.Sprintf("MEMBER_%s_%s", workspaceID, userID)
	memberJSON, err := ctx.GetStub().GetState(memberKey)
	if err != nil {
		return err
	}
	if memberJSON == nil {
		return fmt.Errorf("le membre %s n'existe pas dans le workspace %s", userID, workspaceID)
	}

	var member MemberRole
	if err := json.Unmarshal(memberJSON, &member); err != nil {
		return err
	}

	if member.Status == "REVOKED" {
		return nil
	}
	if err := recordRoleChange(ctx, workspaceID, userID, actor, member.Role, "", reason); err != nil {
		return err
	}
	member.Status = "REVOKED"
	updatedJSON, err := json.Marshal(member)
	if err != nil {
		return err
	}

	return ctx.GetStub().PutState(memberKey, updatedJSON)
}

func (s *SmartContract) CheckPermission(ctx contractapi.TransactionContextInterface, workspaceID string, userID string, requiredRole string) (bool, error) {
	global, err := s.effectiveGlobalAuditor(ctx, workspaceID, userID)
	if err != nil {
		return false, err
	}
	if global != nil {
		return requiredRole == "Auditor", nil
	}
	member, err := s.readMember(ctx, workspaceID, userID)
	if err != nil {
		return false, err
	}
	if member == nil || member.Status != "ACTIVE" {
		return false, nil
	}

	if member.Role == "Auditor" {
		mandate, err := s.globalAuditor(ctx, userID)
		if err != nil || mandate != nil {
			return false, err
		}
	}

	// System Administrator et Workspace Manager ont les droits d'administration sur le workspace
	if member.Role == "System Administrator" || member.Role == "Workspace Manager" {
		return true, nil
	}

	return member.Role == requiredRole, nil
}

func (s *SmartContract) GetWorkspace(ctx contractapi.TransactionContextInterface, workspaceID string) (*Workspace, error) {
	wsKey := fmt.Sprintf("WORKSPACE_%s", workspaceID)
	wsJSON, err := ctx.GetStub().GetState(wsKey)
	if err != nil {
		return nil, err
	}
	if wsJSON == nil {
		return nil, fmt.Errorf("workspace %s introuvable", workspaceID)
	}

	var ws Workspace
	if err := json.Unmarshal(wsJSON, &ws); err != nil {
		return nil, err
	}
	return &ws, nil
}

func (s *SmartContract) GetMember(ctx contractapi.TransactionContextInterface, workspaceID string, userID string) (*MemberRole, error) {
	global, err := s.effectiveGlobalAuditor(ctx, workspaceID, userID)
	if err != nil {
		return nil, err
	}
	if global != nil {
		return global, nil
	}
	member, err := s.readMember(ctx, workspaceID, userID)
	if err != nil {
		return nil, err
	}
	if member == nil {
		return nil, fmt.Errorf("membre %s introuvable dans le workspace %s", userID, workspaceID)
	}
	if member.Role == "Auditor" {
		mandate, err := s.globalAuditor(ctx, userID)
		if err != nil {
			return nil, err
		}
		if mandate != nil {
			member.Status = "REVOKED"
		}
	}
	return member, nil
}

func (s *SmartContract) readMember(ctx contractapi.TransactionContextInterface, workspaceID, userID string) (*MemberRole, error) {
	memberKey := fmt.Sprintf("MEMBER_%s_%s", workspaceID, userID)
	memberJSON, err := ctx.GetStub().GetState(memberKey)
	if err != nil || memberJSON == nil {
		return nil, err
	}
	var member MemberRole
	if err := json.Unmarshal(memberJSON, &member); err != nil {
		return nil, err
	}
	if member.WorkspaceID != workspaceID || member.UserID != userID {
		return nil, nil
	}
	return &member, nil
}

func main() {
	chaincode, err := contractapi.NewChaincode(&SmartContract{})
	if err != nil {
		fmt.Printf("Erreur creation chaincode WorkspaceGovernance: %s", err.Error())
		return
	}
	start := chaincode.Start
	if address := os.Getenv("CHAINRAG_CHAINCODE_ADDRESS"); address != "" {
		server := &shim.ChaincodeServer{
			CCID: os.Getenv("CHAINRAG_CHAINCODE_ID"), Address: address,
			CC: chaincode, TLSProps: shim.TLSProperties{Disabled: true},
		}
		start = server.Start
	}
	if err := start(); err != nil {
		fmt.Printf("Erreur demarrage chaincode: %s", err.Error())
	}
}
