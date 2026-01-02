package cmd

import (
	"context"
	"sync"
	"testing"

	"github.com/evanjarrett/homelab/internal/config"
	"github.com/evanjarrett/homelab/internal/talos"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

// ============================================================================
// runStatusWithClient() Tests
// ============================================================================

func TestRunStatusWithClient_AllNodesReachable(t *testing.T) {
	cfg = &config.Config{
		Settings: config.Settings{
			FactoryBaseURL:        "https://factory.talos.dev",
			DefaultTimeoutSeconds: 600,
		},
		Profiles: map[string]config.Profile{
			"profile-a": {Arch: "amd64", Platform: "metal", Secureboot: false},
		},
		Nodes: []config.Node{
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleControlPlane},
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleWorker},
		},
	}

	mock := &talos.MockClient{
		GetNodeStatusFunc: func(ctx context.Context, nodeIP, profile, role string, secureboot bool) talos.NodeStatus {
			return talos.NodeStatus{
				IP:         nodeIP,
				Profile:    profile,
				Role:       role,
				Version:    "1.9.0",
				Reachable:  true,
				Secureboot: secureboot,
			}
		},
	}

	err := runStatusWithClient(context.Background(), mock)
	require.NoError(t, err)
}

func TestRunStatusWithClient_SomeNodesUnreachable(t *testing.T) {
	cfg = &config.Config{
		Settings: config.Settings{
			FactoryBaseURL:        "https://factory.talos.dev",
			DefaultTimeoutSeconds: 600,
		},
		Profiles: map[string]config.Profile{
			"profile-a": {Arch: "amd64", Platform: "metal", Secureboot: false},
		},
		Nodes: []config.Node{
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleControlPlane},
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleWorker},
		},
	}

	mock := &talos.MockClient{
		GetNodeStatusFunc: func(ctx context.Context, nodeIP, profile, role string, secureboot bool) talos.NodeStatus {
			reachable := nodeIP == "LAN_IP" // Only first node is reachable
			version := "1.9.0"
			if !reachable {
				version = "N/A"
			}
			return talos.NodeStatus{
				IP:         nodeIP,
				Profile:    profile,
				Role:       role,
				Version:    version,
				Reachable:  reachable,
				Secureboot: secureboot,
			}
		},
	}

	err := runStatusWithClient(context.Background(), mock)
	require.NoError(t, err)
}

func TestRunStatusWithClient_MixedRoles(t *testing.T) {
	cfg = &config.Config{
		Settings: config.Settings{
			FactoryBaseURL:        "https://factory.talos.dev",
			DefaultTimeoutSeconds: 600,
		},
		Profiles: map[string]config.Profile{
			"profile-a": {Arch: "amd64", Platform: "metal", Secureboot: false},
			"profile-b": {Arch: "arm64", Platform: "metal", Secureboot: true},
		},
		Nodes: []config.Node{
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleControlPlane},
			{IP: "LAN_IP", Profile: "profile-a", Role: config.RoleWorker},
			{IP: "LAN_IP", Profile: "profile-b", Role: config.RoleControlPlane},
			{IP: "LAN_IP", Profile: "profile-b", Role: config.RoleWorker},
		},
	}

	var mu sync.Mutex
	calledWith := make(map[string]bool)
	mock := &talos.MockClient{
		GetNodeStatusFunc: func(ctx context.Context, nodeIP, profile, role string, secureboot bool) talos.NodeStatus {
			mu.Lock()
			calledWith[nodeIP] = true
			mu.Unlock()
			return talos.NodeStatus{
				IP:         nodeIP,
				Profile:    profile,
				Role:       role,
				Version:    "1.9.0",
				Reachable:  true,
				Secureboot: secureboot,
			}
		},
	}

	err := runStatusWithClient(context.Background(), mock)
	require.NoError(t, err)

	// All nodes should have been queried
	assert.True(t, calledWith["LAN_IP"])
	assert.True(t, calledWith["LAN_IP"])
	assert.True(t, calledWith["LAN_IP"])
	assert.True(t, calledWith["LAN_IP"])
}

func TestRunStatusWithClient_SecurebootIndicators(t *testing.T) {
	cfg = &config.Config{
		Settings: config.Settings{
			FactoryBaseURL:        "https://factory.talos.dev",
			DefaultTimeoutSeconds: 600,
		},
		Profiles: map[string]config.Profile{
			"secureboot":    {Arch: "amd64", Platform: "metal", Secureboot: true},
			"no-secureboot": {Arch: "amd64", Platform: "metal", Secureboot: false},
		},
		Nodes: []config.Node{
			{IP: "LAN_IP", Profile: "secureboot", Role: config.RoleControlPlane},
			{IP: "LAN_IP", Profile: "no-secureboot", Role: config.RoleWorker},
		},
	}

	var mu sync.Mutex
	securebootNodes := make(map[string]bool)
	mock := &talos.MockClient{
		GetNodeStatusFunc: func(ctx context.Context, nodeIP, profile, role string, secureboot bool) talos.NodeStatus {
			mu.Lock()
			securebootNodes[nodeIP] = secureboot
			mu.Unlock()
			return talos.NodeStatus{
				IP:         nodeIP,
				Profile:    profile,
				Role:       role,
				Version:    "1.9.0",
				Reachable:  true,
				Secureboot: secureboot,
			}
		},
	}

	err := runStatusWithClient(context.Background(), mock)
	require.NoError(t, err)

	// Verify correct secureboot values were passed
	assert.True(t, securebootNodes["LAN_IP"], "secureboot profile should have secureboot=true")
	assert.False(t, securebootNodes["LAN_IP"], "no-secureboot profile should have secureboot=false")
}

func TestRunStatusWithClient_EmptyConfig(t *testing.T) {
	cfg = &config.Config{
		Settings: config.Settings{
			FactoryBaseURL:        "https://factory.talos.dev",
			DefaultTimeoutSeconds: 600,
		},
		Profiles: map[string]config.Profile{},
		Nodes:    []config.Node{},
	}

	mock := &talos.MockClient{}

	err := runStatusWithClient(context.Background(), mock)
	require.NoError(t, err)
}
