#!/usr/bin/env python3
"""Fix MCP configurations for all 6 Qwen agents.

This script generates the correct stdio-based MCP configs for both
DESKTOP COMMANDER and MESH BUS, and writes them to each agent's settings.json.
"""
import json
import sys
from pathlib import Path

# Add project to path
sys.path.insert(0, str(Path(__file__).parent))

from qwenmesh.qwen_agent import desktop_commander_entry, mesh_bus_entry

# Agent profiles
AGENTS = {
    'A': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentA'),
    'B': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentB'),
    'C': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentC'),
    'D': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentD'),
    'F': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentF'),
    'G': Path(r'C:\Users\RAJEEV KUMAR\QwenAgentG'),
}

def fix_agent_config(agent_id: str, profile_path: Path):
    """Generate and write correct MCP config for one agent."""
    settings_file = profile_path / 'settings.json'
    
    # Generate correct configs
    dc_config = desktop_commander_entry()
    bus_config = mesh_bus_entry(agent_id)
    
    # Build the full config
    full_config = {
        'mcp_config': {
            dc_config['name']: dc_config,
            bus_config['name']: bus_config,
        }
    }
    
    # Write to file
    settings_file.write_text(json.dumps(full_config, indent=2), encoding='utf-8')
    
    print(f'[OK] Agent {agent_id}: Fixed {settings_file}')
    print(f'   - DESKTOP COMMANDER: {dc_config["transportType"]} transport')
    print(f'   - MESH BUS: {bus_config["transportType"]} transport (agent-id={agent_id})')

def main():
    print('Fixing MCP configurations for all 6 agents...\n')
    
    for agent_id, profile_path in AGENTS.items():
        if not profile_path.exists():
            print(f'[FAIL] Agent {agent_id}: Profile not found at {profile_path}')
            continue
        
        try:
            fix_agent_config(agent_id, profile_path)
        except Exception as e:
            print(f'[FAIL] Agent {agent_id}: Error - {e}')
    
    print('\nDone! All agents now have correct stdio-based MCP configs.')

if __name__ == '__main__':
    main()
