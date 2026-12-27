docker exec -it tax_validator_service python - <<'EOF'
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    url = "http://127.0.0.1:8000/mcp/mcp"
    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])

            rule = await session.call_tool(
                "get_tax_rule",
                {"country_code": "DE", "tax_type": "VAT", "category": "IT_SERVICES"},
            )
            print("RULE:", rule.content)

            audit = await session.call_tool(
                "record_validation_audit",
                {
                    "invoice_id": "INV-PY-01",
                    "vendor_name": "CloudTech Solutions GmbH",
                    "country_code": "DE",
                    "net_amount": 1000.0,
                    "claimed_tax_rate": 19.0,
                    "expected_tax_rate": 19.0,
                    "claimed_tax_amount": 190.0,
                    "expected_tax_amount": 190.0,
                    "is_valid": True,
                    "validation_reason": "Verified via Python MCP client",
                },
            )
            print("AUDIT:", audit.content)

asyncio.run(main())
EOF