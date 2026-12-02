import os
import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()
REGION = os.environ["AWS_REGION"]
KB_ID = os.environ["KB_ID"]
MODEL_ID = os.environ["MODEL_ID"]

# Two clients: one searches the KB, one talks to the model
kb_client = boto3.client("bedrock-agent-runtime", region_name=REGION)
llm_client = boto3.client("bedrock-runtime", region_name=REGION)

SYSTEM_PROMPT = (
    "You are a medical job policy assistant. Answer ONLY using the context provided. "
    "If the answer is not in the context, say: 'I could not find that in the policy documents.' "
    "Cite sources as [1], [2] matching the context numbers."
)


def retrieve(question, top_k=3):
    """Step 1 of RAG: find the most relevant chunks in the Knowledge Base."""
    response = kb_client.retrieve(
        knowledgeBaseId=KB_ID,
        retrievalQuery={"text": question},
    )
    chunks = []
    # Managed KBs reject vectorSearchConfiguration, so limit results here (already sorted by relevance)
    for result in response["retrievalResults"][:top_k]:
        text = result["content"]["text"]
        source = result.get("location", {}).get("s3Location", {}).get("uri", "unknown")
        chunks.append({"text": text, "source": source})
    return chunks


def answer(question, chunks):
    """Step 2 of RAG: let the model write an answer using only those chunks."""
    context = "\n\n".join(f"[{i + 1}] {c['text']}" for i, c in enumerate(chunks))
    response = llm_client.converse(
        modelId=MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=[{
            "role": "user",
            "content": [{"text": f"Context:\n{context}\n\nQuestion: {question}"}],
        }],
        inferenceConfig={"maxTokens": 400, "temperature": 0.2},
    )
    usage = response["usage"]
    print(f"   (tokens in: {usage['inputTokens']}, out: {usage['outputTokens']})")
    return response["output"]["message"]["content"][0]["text"]


if __name__ == "__main__":
    print("Policy Assistant - type 'exit' to quit\n")
    while True:
        question = input("You: ").strip()
        if question.lower() in ("exit", "quit"):
            break
        if not question:
            continue
        chunks = retrieve(question)
        try:
            print(f"\nAgent: {answer(question, chunks)}")
        except ClientError as e:
            # Model is blocked (quota 0) -> still show what the KB found
            print(f"\n[Model unavailable: {e.response['Error']['Message']}]")
            print("Showing matching policy passages instead:\n")
            for i, c in enumerate(chunks):
                print(f"[{i + 1}] {c['text'][:300]}...\n")
        print("Sources:")
        for i, c in enumerate(chunks):
            print(f"  [{i + 1}] {c['source']}")
        print()
