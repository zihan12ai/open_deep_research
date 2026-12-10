"""Configuration management for the Open Deep Research system."""

import os
from contextvars import ContextVar
from enum import Enum
from typing import Any, List, Literal, Optional

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

frozen_task_settings: ContextVar[dict | None] = ContextVar("frozen_task_settings", default=None)


class SearchAPI(Enum):
    """Enumeration of available search API providers."""
    
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    TAVILY = "tavily"
    NONE = "none"

class MCPConfig(BaseModel):
    """Configuration for Model Context Protocol (MCP) servers."""
    
    url: Optional[str] = Field(
        default=None,
        optional=True,
    )
    """The URL of the MCP server"""
    tools: Optional[List[str]] = Field(
        default=None,
        optional=True,
    )
    """The tools to make available to the LLM"""
    auth_required: Optional[bool] = Field(
        default=False,
        optional=True,
    )
    """Whether the MCP server requires authentication"""

class Configuration(BaseModel):
    """Main configuration class for the Deep Research agent."""
    
    # General Configuration
    max_structured_output_retries: int = Field(
        default=2, ge=1, le=5,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 2,
                "min": 1,
                "max": 5,
                "description": "Total application attempts per model or search call, including the first; SDK retries are disabled"
            }
        }
    )
    allow_clarification: bool = Field(
        default=True,
        metadata={
            "x_oap_ui_config": {
                "type": "boolean",
                "default": True,
                "description": "Whether to allow the researcher to ask the user clarifying questions before starting research"
            }
        }
    )
    max_concurrent_research_units: int = Field(
        default=5, ge=1, le=20,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 5,
                "min": 1,
                "max": 20,
                "step": 1,
                "description": "Maximum number of research units to run concurrently. This will allow the researcher to use multiple sub-agents to conduct research. Note: with more concurrency, you may run into rate limits."
            }
        }
    )
    # Research Configuration
    search_api: SearchAPI = Field(
        default=SearchAPI.TAVILY,
        metadata={
            "x_oap_ui_config": {
                "type": "select",
                "default": "tavily",
                "description": "Search API to use for research. NOTE: Make sure your Researcher Model supports the selected search API.",
                "options": [
                    {"label": "Tavily", "value": SearchAPI.TAVILY.value},
                    {"label": "OpenAI Native Web Search", "value": SearchAPI.OPENAI.value},
                    {"label": "Anthropic Native Web Search", "value": SearchAPI.ANTHROPIC.value},
                    {"label": "None", "value": SearchAPI.NONE.value}
                ]
            }
        }
    )
    max_researcher_iterations: int = Field(
        default=6,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 6,
                "min": 1,
                "max": 10,
                "step": 1,
                "description": "Maximum number of research iterations for the Research Supervisor. This is the number of times the Research Supervisor will reflect on the research and ask follow-up questions."
            }
        }
    )
    max_react_tool_calls: int = Field(
        default=10,
        metadata={
            "x_oap_ui_config": {
                "type": "slider",
                "default": 10,
                "min": 1,
                "max": 30,
                "step": 1,
                "description": "Maximum number of tool calling iterations to make in a single researcher step."
            }
        }
    )
    # Model Configuration
    model_call_timeout_seconds: float = Field(default=60, gt=0, le=600, description="Wall time limit for each model attempt")
    tool_call_timeout_seconds: float = Field(default=90, gt=0, le=600, description="Total time for one tool including nested model/search calls and retries")
    compression_input_max_chars: int = Field(default=16000, ge=1000, le=200000, description="Character budget for compression evidence, excluding fixed instructions")
    max_search_queries: int = Field(default=4, ge=0, le=100, description="Shared logical Tavily query slots per research execution; transport retries reuse a slot")
    max_search_results: int = Field(default=3, ge=1, le=10, description="Maximum Tavily results per query")
    artifacts_dir: str = Field(default=".research_tasks", description="Local task evidence and query budget storage")
    task_timeout_seconds: float = Field(default=1200, gt=0, le=14400)
    max_model_calls: int = Field(default=60, ge=1, le=1000)
    quality_min_sources: int = Field(default=3, ge=1, le=30)
    max_quality_revisions: int = Field(default=1, ge=0, le=2)
    summary_timeout_seconds: float = Field(default=20, gt=0, le=120)
    quality_search_reserve: int = Field(default=2, ge=0, le=20, description="Queries reserved for quality-driven supplementary research; at least one query remains for initial research")
    stream_long_generations: bool = Field(default=True, description="Use streamed OpenAI-compatible calls for compression and report generation")
    stream_idle_timeout_seconds: float = Field(default=90, gt=0, le=600)
    stream_total_timeout_seconds: float = Field(default=300, gt=0, le=1800)
    max_retry_delay_seconds: float = Field(default=120, gt=0, le=600)
    supervisor_input_max_chars: int = Field(default=24000, ge=4000, le=200000)
    report_findings_max_chars: int = Field(default=24000, ge=4000, le=200000)
    openai_base_url: Optional[str] = Field(
        default=None,
        description="Base URL for OpenAI-compatible models, including the /v1 path when required. Applies only to models prefixed with openai:.",
    )
    openai_structured_output_method: Literal["json_schema", "function_calling"] = Field(
        default="json_schema",
        description="Use function_calling for OpenAI-compatible endpoints that do not support native JSON schema output.",
    )
    summarization_model: str = Field(
        default="openai:gpt-4.1-mini",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1-mini",
                "description": "Model for summarizing research results from Tavily search results"
            }
        }
    )
    summarization_model_max_tokens: int = Field(
        default=8192,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 8192,
                "description": "Maximum output tokens for summarization model"
            }
        }
    )
    max_content_length: int = Field(
        default=50000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 50000,
                "min": 1000,
                "max": 200000,
                "description": "Maximum character length for webpage content before summarization"
            }
        }
    )
    research_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for conducting research. NOTE: Make sure your Researcher Model supports the selected search API."
            }
        }
    )
    research_model_max_tokens: int = Field(
        default=10000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 10000,
                "description": "Maximum output tokens for research model"
            }
        }
    )
    compression_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for compressing research findings from sub-agents. NOTE: Make sure your Compression Model supports the selected search API."
            }
        }
    )
    compression_model_max_tokens: int = Field(
        default=8192,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 8192,
                "description": "Maximum output tokens for compression model"
            }
        }
    )
    final_report_model: str = Field(
        default="openai:gpt-4.1",
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "default": "openai:gpt-4.1",
                "description": "Model for writing the final report from all research findings"
            }
        }
    )
    final_report_model_max_tokens: int = Field(
        default=10000,
        metadata={
            "x_oap_ui_config": {
                "type": "number",
                "default": 10000,
                "description": "Maximum output tokens for final report model"
            }
        }
    )
    # MCP server configuration
    mcp_config: Optional[MCPConfig] = Field(
        default=None,
        optional=True,
        metadata={
            "x_oap_ui_config": {
                "type": "mcp",
                "description": "MCP server configuration"
            }
        }
    )
    mcp_prompt: Optional[str] = Field(
        default=None,
        optional=True,
        metadata={
            "x_oap_ui_config": {
                "type": "text",
                "description": "Any additional instructions to pass along to the Agent regarding the MCP tools that are available to it."
            }
        }
    )


    @classmethod
    def from_runnable_config(
        cls, config: Optional[RunnableConfig] = None
    ) -> "Configuration":
        """Create a Configuration instance from a RunnableConfig."""
        configurable = config.get("configurable", {}) if config else {}
        frozen = frozen_task_settings.get()
        field_names = list(cls.model_fields.keys())
        values: dict[str, Any] = {
            field_name: frozen.get(field_name, configurable.get(field_name)) if frozen is not None else os.environ.get(field_name.upper(), configurable.get(field_name))
            for field_name in field_names
        }
        return cls(**{k: v for k, v in values.items() if v is not None})

    class Config:
        """Pydantic configuration."""
        
        arbitrary_types_allowed = True
