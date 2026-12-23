"""Declared AI crawler and agent identification (BR-20). No fingerprinting."""

# (token, operator) - AI-specific agents only; general search crawlers are excluded on purpose.
KNOWN_AI_CRAWLERS = [
    ("GPTBot", "OpenAI"), ("OAI-SearchBot", "OpenAI"), ("ChatGPT-User", "OpenAI"),
    ("ClaudeBot", "Anthropic"), ("Claude-SearchBot", "Anthropic"), ("Claude-User", "Anthropic"),
    ("PerplexityBot", "Perplexity"), ("Perplexity-User", "Perplexity"),
    ("Google-CloudVertexBot", "Google"), ("Amazonbot", "Amazon"), ("meta-externalagent", "Meta"),
    ("MistralAI-User", "Mistral"), ("DuckAssistBot", "DuckDuckGo"), ("CCBot", "Common Crawl"),
]

# robots.txt tokens evaluated by audit check C5
MAJOR_AI_ROBOTS_TOKENS = [
    "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
    "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended",
]

AGENT_NAMES = [
    ("agentdesk-demo-chat", "AgentDesk demo chat"), ("claude", "Claude"), ("anthropic", "Claude"),
    ("chatgpt", "ChatGPT"), ("openai", "ChatGPT"), ("perplexity", "Perplexity"),
    ("gemini", "Gemini"), ("google", "Gemini"), ("inspector", "MCP Inspector"),
]


def identify_crawler(user_agent: str | None) -> tuple[str, str] | None:
    ua = (user_agent or "").lower()
    for token, operator in KNOWN_AI_CRAWLERS:
        if token.lower() in ua:
            return token, operator
    return None


def identify_agent(client_name: str | None, user_agent: str | None) -> str:
    for source in (client_name, user_agent):
        text = (source or "").lower()
        for needle, display in AGENT_NAMES:
            if needle in text:
                return display
    if client_name and client_name.strip():
        return client_name.strip()[:60]
    return "Unknown agent"
