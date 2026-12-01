from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

response = OpenAI().chat.completions.create(
    model="gemini-flash-latest",
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Write a poem about the beauty of nature."}
    ]
)
print(response.choices[0].message)