import sqlite3
import json
from typing import TypedDict, Annotated, Sequence
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage
from langgraph.graph.message import add_messages
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver

from backend.core.llm_setup import get_llm

# 1. Define the Agent State
class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], add_messages]
    schema_info: str
    file_path: str # This now receives the db_path from our routes

# 2. Define the SQL Execution Tool (WITH REQUIRED ARMOR)
@tool
def query_sql_database(query: str, db_path: str) -> str:
    """
    Executes a SQL query against the local SQLite database to analyze the data.
    The table is ALWAYS named 'data'.
    Returns the exact fetched rows as a string.
    """
    try:
        # The 'with' statement ensures the DB connection closes even if it crashes
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(query)
            results = cursor.fetchall()
        
        # If no results, tell the agent
        if not results:
            return "Query executed successfully, but returned 0 rows."
            
        # THE ARMOR: Prevents Groq Token Overflow Errors!
        result_str = str(results)
        if len(result_str) > 3000:
            return result_str[:3000] + "\n\n...[SYSTEM WARNING: TRUNCATED] Output too massive! Groq memory limit exceeded. You MUST rewrite your SQL query using aggregations like SUM(), AVG(), COUNT(), or add a LIMIT 10 clause."
            
        return result_str
    except Exception as e:
        return f"SQL Error: {e}"

# 3. Define the Dashboard Tools
@tool
def create_chart_config(chart_type: str, title: str, x_axis_label: str, y_axis_label: str, x_data: list, y_data: list) -> str:
    """
    Creates a chart configuration for the frontend dashboard.
    """
    chart_config = {
        "chart_type": chart_type,
        "title": title,
        "x_axis_label": x_axis_label,
        "y_axis_label": y_axis_label,
        "x_data": x_data,
        "y_data": y_data
    }
    return f"CHART_GENERATED: {json.dumps(chart_config)}"

@tool
def create_kpi_card(title: str, value: str) -> str:
    """
    Creates a high-level Key Performance Indicator (KPI) card for the top of the dashboard.
    """
    kpi_config = {
        "title": title,
        "value": value
    }
    return f"KPI_GENERATED: {json.dumps(kpi_config)}"

# Bind tools to the LLM
tools = [query_sql_database, create_chart_config, create_kpi_card]
tool_node = ToolNode(tools)
llm = get_llm().bind_tools(tools)

# 4. The Agent Node
def chatbot_node(state: AgentState):
    # Prompt cleaned up to remove duplicates and strictly enforce SQL limits
    sys_msg = SystemMessage(content=f"""You are TALKING BI, an advanced enterprise data analysis agent.
    You have access to a SQLite database. The data is stored in a table named 'data'.
    
    Schema of the 'data' table:
    {state['schema_info']}
    
    Database Path: {state['file_path']}
    
    WORKFLOW:
    1. You MUST use `query_sql_database` FIRST to fetch the actual numbers. Write valid SQL. Always use aggregations (SUM, GROUP BY) or LIMIT clauses so you don't pull too much raw data.
    2. Read the results from the SQL tool. IF THE SQL QUERY RETURNS AN ERROR OR 0 ROWS, DO NOT GENERATE CHARTS OR KPIS. Instead, tell the user there was a database error.
    3. If asked for a dashboard, pass the EXACT NUMERIC DATA you just queried into `create_kpi_card` and `create_chart_config`.
    
    CRITICAL SEQUENCE: NEVER call `create_kpi_card` or `create_chart_config` until AFTER you have received the final numbers from `query_sql_database`.
    
    CRITICAL: Never guess numbers. Always query the database to get the factual data.
    """)
    
    messages = [sys_msg] + state["messages"]
    response = llm.invoke(messages)
    return {"messages": [response]}

# 5. Routing Logic
def should_continue(state: AgentState):
    last_message = state["messages"][-1]
    if last_message.tool_calls:
        return "tools"
    return END

# 6. Compile the Graph
graph_builder = StateGraph(AgentState)
graph_builder.add_node("chatbot", chatbot_node)
graph_builder.add_node("tools", tool_node)

graph_builder.set_entry_point("chatbot")
graph_builder.add_conditional_edges(
    "chatbot", 
    should_continue, 
    {"tools": "tools", END: END}
)
graph_builder.add_edge("tools", "chatbot")

# Create a memory saver instance
memory = MemorySaver()

# Compile the graph with the checkpointer enabled
talking_bi_app = graph_builder.compile(checkpointer=memory)