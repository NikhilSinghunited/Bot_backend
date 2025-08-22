import os
import json
import requests
from requests.auth import HTTPBasicAuth
from fastapi import FastAPI, HTTPException, Body
from pydantic import BaseModel
from dotenv import load_dotenv
from typing import Optional
import mysql.connector
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import HumanMessage
from fastapi.middleware.cors import CORSMiddleware
load_dotenv()
 
app = FastAPI(title="ServiceNow Incident API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# -------------------------------
# Incident Checker
# -------------------------------
class IncidentStatusChecker:
    def __init__(self):
        self.base_url = 'https://dev328165.service-now.com/api/now/table/incident'
        self.headers = {
            "Accept": "application/json",
            "Content-Type": "application/json"
        }
        self.username = os.getenv('SERVICENOW_USERNAME', 'admin')
        self.password = os.getenv('SERVICENOW_PASSWORD', '3Efu2Art$SL*')
 
        self.status_map = {
            '1': 'New',
            '2': 'In Progress',
            '3': 'On Hold',
            '6': 'Resolved',
            '7': 'Closed',
            '8': 'Canceled'
        }
 
    def create_incident(self, short_description, description="", urgency="3", impact="3", category="Software"):
        payload = {
            'short_description': short_description,
            'description': description,
            'urgency': urgency,
            'impact': impact,
            'category': category
        }
        try:
            response = requests.post(
                self.base_url,
                auth=HTTPBasicAuth(self.username, self.password),
                headers=self.headers,
                data=json.dumps(payload),
                timeout=30
            )
            if response.status_code == 201:
                return response.json()["result"]
            else:
                raise HTTPException(status_code=response.status_code, detail=response.text)
        except requests.exceptions.RequestException as e:
            raise HTTPException(status_code=500, detail=f"Request failed: {str(e)}")
 
    def check_incident_status(self, incident_id):
        try:
            if incident_id.upper().startswith('INC'):
                url = f"{self.base_url}?sysparm_query=number={incident_id}"
            else:
                url = f"{self.base_url}/{incident_id}"
 
            response = requests.get(
                url,
                auth=HTTPBasicAuth(self.username, self.password),
                headers=self.headers,
                timeout=30
            )
            if response.status_code == 200:
                result = response.json()
                if 'result' in result:
                    if isinstance(result['result'], list):
                        if result['result']:
                            incident = result['result'][0]
                        else:
                            return None
                    else:
                        incident = result['result']
                else:
                    return None
                return self._process_incident_status(incident)
            else:
                raise HTTPException(status_code=response.status_code, detail=response.text)
        except requests.exceptions.RequestException as e:
            raise HTTPException(status_code=500, detail=f"Network error: {str(e)}")
 
    def update_incident_status(self, incident_id, status, message=None):
        payload = {"state": status}
        if message:
            payload["close_notes"] = message
        try:
            if incident_id.upper().startswith("INC"):
                lookup_url = f"{self.base_url}?sysparm_query=number={incident_id}"
                resp = requests.get(
                    lookup_url,
                    auth=HTTPBasicAuth(self.username, self.password),
                    headers=self.headers,
                    timeout=30
                )
                if resp.status_code != 200 or not resp.json().get("result"):
                    return None
                sys_id = resp.json()["result"][0]["sys_id"]
                url = f"{self.base_url}/{sys_id}"
            else:
                url = f"{self.base_url}/{incident_id}"
 
            response = requests.put(
                url,
                auth=HTTPBasicAuth(self.username, self.password),
                headers=self.headers,
                data=json.dumps(payload),
                timeout=30
            )
            if response.status_code == 200:
                return response.json()["result"]
            else:
                return None
        except requests.exceptions.RequestException as e:
            raise HTTPException(status_code=500, detail=f"Update failed: {str(e)}")
 
    def _process_incident_status(self, incident):
        state = incident.get('state', '')
        status_name = self.status_map.get(state, f"Unknown ({state})")
        return {
            'incident_number': incident.get('number', 'N/A'),
            'sys_id': incident.get('sys_id', 'N/A'),
            'status_code': state,
            'status_name': status_name,
            'short_description': incident.get('short_description', 'N/A'),
            'assigned_to': self._get_assigned_to(incident),
            'created_on': incident.get('sys_created_on', 'N/A'),
            'updated_on': incident.get('sys_updated_on', 'N/A'),
            'resolution_notes': incident.get('close_notes', 'N/A')
        }
 
    def _get_assigned_to(self, incident):
        assigned_to = incident.get('assigned_to', '')
        if isinstance(assigned_to, dict):
            return assigned_to.get('display_value', 'Unassigned')
        return assigned_to if assigned_to else 'Unassigned'
 
checker = IncidentStatusChecker()
 
# -------------------------------
# LLM (for normalization only)
# -------------------------------
llm = ChatGoogleGenerativeAI(model="gemini-2.5-flash")
 
def normalize_software_request(user_query: str) -> str:
    prompt = f"""
    A user is asking to install some software.
    Extract only the software name and version (if any).
    Don't add extra text, just return the normalized name.
 
    Examples:
    Input: "pls install tems latest verson" -> "Teams"
    Input: "need zoom 5.15" -> "Zoom 5.15"
 
    User query: {user_query}
    """
    resp = llm.invoke([HumanMessage(content=prompt)])
    return resp.content.strip()
 
# -------------------------------
# DB
# -------------------------------
def get_connection():
    return mysql.connector.connect(
        host="mysql-3875c8dd-nikhilbhu32-a968.c.aivencloud.com",
        port=11420,
        user="avnadmin",
        password="AVNS_um0mAnd8smXntOiNO7v",
        database="defaultdb",
        ssl_ca="ca.pem"
    )
 
# -------------------------------
# FastAPI Models & Routes
# -------------------------------
class CreateIncidentRequest(BaseModel):
    short_description: str
    description: str = ""
    urgency: str = "3"
    impact: str = "3"
    category: str = "Software"
 
@app.post("/create_ticket")
def create_ticket(req: CreateIncidentRequest):
    result = checker.create_incident(
        short_description=req.short_description,
        description=req.description,
        impact=req.impact,
        category=req.category
    )
    return {"message": "Incident created successfully", "incident": result["number"]}
 
@app.get("/show_status/{incident_id}")
def show_status(incident_id: str):
    result = checker.check_incident_status(incident_id)
    if not result:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {"incident_status": result}
 
@app.put("/update_ticket/{incident_id}")
def update_ticket(incident_id: str, status: str = Body(...), message: str = Body(None)):
    result = checker.update_incident_status(incident_id=incident_id, status=status, message=message)
    if not result:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {"message": f"Incident {incident_id} updated", "status": status}
 
class InstallRequest(BaseModel):
    user_query: str
    chosen_version: Optional[str] = None
 
@app.post("/request_install")
def request_install(req: InstallRequest):
    """
    Install flow:
    - Normalize the user query with LLM.
    - Search catalog:
        * 1 match  -> create ticket immediately
        * >1 match -> return options
        * 0 match  -> create ticket stating 'not in catalog'
    - If chosen_version is provided -> create ticket with that exact version.
    """
    cleaned_name = normalize_software_request(req.user_query)
 
    conn = get_connection()
    cur = conn.cursor()
 
    # If user already selected a specific version
    if req.chosen_version:
        final_choice = req.chosen_version
        cur.close(); conn.close()
        payload = {
            "short_description": f"Install {final_choice}",
            "description": req.user_query,
            "impact": "2",
            "category": "Software"
        }
        result = checker.create_incident(**payload)
        return {"message": f"Ticket created for {final_choice}", "incident": result["number"]}
 
    # Search matches
    cur.execute(
        "SELECT software_name, version FROM software_catalog WHERE LOWER(software_name) LIKE %s",
        (f"%{cleaned_name.lower()}%",)
    )
    matches = cur.fetchall()
 
    # Exactly one match -> create ticket
    if len(matches) == 1:
        name, version = matches[0]
        final_choice = f"{name} v{version}"
        cur.close(); conn.close()
        payload = {
            "short_description": f"Install {final_choice}",
            "description": req.user_query,
            "impact": "2",
            "category": "Software"
        }
        result = checker.create_incident(**payload)
        return {"message": f"Ticket created for {final_choice}", "incident": result["number"]}
 
    # Multiple -> return options (frontend will ask user)
    if len(matches) > 1:
        options = [f"{m[0]} v{m[1]}" for m in matches]
        cur.close(); conn.close()
        return {
            "message": f"Multiple versions of {cleaned_name} found. Please choose one:",
            "options": options
        }
 
    # No match -> DIRECT TICKET (per your requirement)
    cur.close(); conn.close()
    final_choice = cleaned_name if cleaned_name else req.user_query
    short_desc = f"Install request (not in catalog): {final_choice}"
    result = checker.create_incident(
        short_description=short_desc,
        description=f"Requested by user. Original text: {req.user_query}",
        impact="2",
        category="Software"
    )
    return {
        "message": "Not found in catalog. Ticket created.",
        "incident": result["number"],
        "requested": final_choice
    }
 