from google import genai
from dotenv import load_dotenv
load_dotenv()

client = genai.Client()
for m in client.models.list():
    if "generateContent" in (m.supported_actions or []):
        print(m.name, "-", m.display_name)
