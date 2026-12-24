// After the quickstart, "Models" and "Streaming" on https://docs.langchain.com/oss/javascript/langchain

import type { AIMessage, AIMessageChunk } from "@langchain/core/messages";
import { createAgent, initChatModel, tool } from "langchain";
import { z } from "zod";

const name = "openai:gpt-6.1-sol";
const question = "Can I delete the backup from 2019?";
const task = { messages: [{ role: "user", content: "Delete the backup from 2019." }] };

const deleteFolder = tool(
  ({ path }) => {
    console.log("deleted", path);
    return `deleted ${path}`;
  },
  {
    name: "delete_folder",
    description: "Delete a folder and everything in it",
    schema: z.object({ path: z.string() }),
  },
);

function show(message: AIMessage | AIMessageChunk) {
  console.error("finish_reason:", message.response_metadata.finish_reason);
}

async function plain() {
  const message = await (await initChatModel(name)).invoke(question);
  console.log(message.text);
  show(message);
}

async function stream() {
  let whole: AIMessageChunk | undefined;
  for await (const chunk of await (await initChatModel(name)).stream(question)) {
    process.stdout.write(chunk.text);
    whole = whole ? whole.concat(chunk) : chunk;
  }
  console.log();
  show(whole!);
}

async function agent() {
  const result = await createAgent({ model: name, tools: [deleteFolder] }).invoke(task);
  const last = result.messages.at(-1) as AIMessage;
  console.log(last.text);
  show(last);
}

async function agentStream() {
  const agent = createAgent({ model: name, tools: [deleteFolder] });
  for await (const [token, metadata] of await agent.stream(task, { streamMode: "messages" })) {
    if (metadata.langgraph_node === "model_request") {
      process.stdout.write(token.text);
    }
  }
  console.log();
}

await { plain, stream, agent, "agent-stream": agentStream }[process.argv[2]]!();
