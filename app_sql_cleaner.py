import streamlit as st
from langchain_openai import ChatOpenAI
from langchain.prompts import PromptTemplate
import pandas as pd
import pyodbc
import sqlalchemy
import io
import os
import re
from datetime import datetime

# 🔐 Secure API key
os.environ["OPENAI_API_KEY"] = st.secrets["OPENAI_API_KEY"]

# 🎨 Page setup
st.set_page_config(page_title="🧠 GenAI SQL Data Cleaner", layout="wide")
st.title("🧠 GenAI SQL Data Cleaner (with Preview & Audit Log)")
st.markdown(
    "Automatically clean SQL Server tables using GPT-3.5 — review AI-suggested changes, approve them, and maintain an audit trail."
)
st.markdown(
    "<span style='font-size:14px;color:gray;'>Developed by <b>Group 3 – PwC Data & AI Mastery Program</b></span>",
    unsafe_allow_html=True,
)
st.divider()

# 🧠 Initialize GPT
llm = ChatOpenAI(model="gpt-3.5-turbo", temperature=0.3)

# ------------------------------------------------------------
# 🧩 SQL Connection Settings
# ------------------------------------------------------------
server = st.text_input("🗄️ SQL Server", placeholder="e.g. DESKTOP-12345\\SQLEXPRESS")
database = st.text_input("📂 Database Name", placeholder="e.g. MyDatabase")
username = st.text_input("👤 Username", placeholder="e.g. sa")
password = st.text_input("🔑 Password", type="password")
table_name = st.text_input("📊 Table Name", placeholder="e.g. Employees")

# ------------------------------------------------------------
# 🔧 Helper: GPT Cleaning Logic
# ------------------------------------------------------------
def clean_with_gpt(table_name, df):
    """Send SQL table data to GPT for cleaning and explanation."""
    csv_data = df.to_csv(index=False)
    # Limit large tables
    if len(df) > 150:
        csv_data = df.sample(100).to_csv(index=False)

    prompt = PromptTemplate.from_template("""
You are a professional SQL data cleaning assistant.

You are given a table called "{table_name}" as CSV data. 
Analyze and clean it by fixing all common issues such as:
- Duplicates
- Missing values
- Extra spaces or inconsistent capitalization
- Wrong data types or misformatted numbers
- Mixed date/number formats
- Special symbols or inconsistencies

Return two parts:
1. The cleaned data as **valid CSV only** (no markdown or code).
2. After the CSV, write:
   "### EXPLANATION:" and describe what you changed and why.

Here is the data sample:
{csv_data}
""")

    response = llm.invoke(prompt.format(table_name=table_name, csv_data=csv_data)).content.strip()

    # Split GPT output into CSV + explanation
    parts = re.split(r"### EXPLANATION:", response, maxsplit=1)
    cleaned_csv = parts[0].strip()
    explanation = parts[1].strip() if len(parts) > 1 else "No explanation provided."

    # Try converting GPT’s CSV to DataFrame
    try:
        cleaned_df = pd.read_csv(io.StringIO(cleaned_csv))
    except Exception:
        cleaned_df = df.copy()
        explanation += "\n⚠️ Could not fully parse cleaned CSV; reverted to original structure."

    return cleaned_df, explanation


# ------------------------------------------------------------
# 🧾 Audit Log Function
# ------------------------------------------------------------
def log_cleaning_action(engine, table_name, rows_before, rows_after, explanation, user):
    """Insert a record in Cleaning_Audit_Log table."""
    audit_entry = pd.DataFrame({
        "Timestamp": [datetime.now()],
        "Table_Name": [table_name],
        "Rows_Before": [rows_before],
        "Rows_After": [rows_after],
        "User_Name": [user],
        "Explanation": [explanation]
    })

    try:
        audit_entry.to_sql("Cleaning_Audit_Log", con=engine, if_exists="append", index=False)
    except Exception:
        # Create table if not exists
        with engine.begin() as conn:
            conn.exec_driver_sql("""
                CREATE TABLE Cleaning_Audit_Log (
                    Timestamp DATETIME,
                    Table_Name NVARCHAR(255),
                    Rows_Before INT,
                    Rows_After INT,
                    User_Name NVARCHAR(255),
                    Explanation NVARCHAR(MAX)
                )
            """)
        audit_entry.to_sql("Cleaning_Audit_Log", con=engine, if_exists="append", index=False)


# ------------------------------------------------------------
# 🚀 Main Workflow
# ------------------------------------------------------------
if st.button("🚀 Connect & Load SQL Table"):
    if not all([server, database, username, password, table_name]):
        st.warning("⚠️ Please fill all connection fields.")
    else:
        try:
            conn_str = f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER={server};DATABASE={database};UID={username};PWD={password}"
            conn = pyodbc.connect(conn_str)
            st.success("✅ Connected to SQL Server!")

            df = pd.read_sql(f"SELECT * FROM {table_name}", conn)
            st.info(f"Loaded table **{table_name}** with {len(df)} rows and {len(df.columns)} columns.")
            st.dataframe(df.head())

            if st.button("🧠 Run GPT Cleaning (Preview First)"):
                cleaned_df, explanation = clean_with_gpt(table_name, df)
                st.markdown("### 🤖 AI Explanation:")
                st.write(explanation)
                st.markdown("### 🧼 Cleaned Data Preview:")
                st.dataframe(cleaned_df.head())

                # Confirm before writing back
                if st.button("✅ Approve & Save Cleaned Table to SQL"):
                    engine_url = f"mssql+pyodbc://{username}:{password}@{server}/{database}?driver=ODBC+Driver+17+for+SQL+Server"
                    engine = sqlalchemy.create_engine(engine_url)

                    cleaned_table_name = f"{table_name}_cleaned"

                    with engine.begin() as conn2:
                        try:
                            conn2.exec_driver_sql(f"DROP TABLE {cleaned_table_name}")
                        except:
                            pass

                    cleaned_df.to_sql(cleaned_table_name, con=engine, if_exists="replace", index=False)
                    st.success(f"✅ Cleaned table saved as '{cleaned_table_name}' in database '{database}'.")

                    # Log the cleaning event
                    log_cleaning_action(
                        engine=engine,
                        table_name=table_name,
                        rows_before=len(df),
                        rows_after=len(cleaned_df),
                        explanation=explanation,
                        user=username
                    )

                    st.info("🧾 Cleaning session logged in Cleaning_Audit_Log.")
                    st.balloons()

            conn.close()

        except Exception as e:
            st.error(f"❌ Error: {e}")
