// After the quickstart, "Models" and "Streaming" on https://docs.langchain.com/oss/javascript/langchain

import type { AIMessage, AIMessageChunk } from "@langchain/core/messages";
import { createAgent, createMiddleware, initChatModel, tool } from "langchain";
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

/** Throw if the answer was cut off, and with it perhaps the arguments of a tool call. */
function check(message: AIMessage | AIMessageChunk | undefined) {
  const reason = message?.response_metadata.finish_reason as string | undefined;
  if (!reason || ["length", "content_filter", "incomplete"].includes(reason)) {
    throw new Error(`the answer is not complete (finish_reason: ${reason})`);
  }
  if (message!.invalid_tool_calls?.length) {
    throw new Error(`the arguments are not valid JSON: ${message!.invalid_tool_calls![0].args}`);
  }
}

const checkBeforeToolsRun = createMiddleware({
  name: "CheckBeforeToolsRun",
  afterModel: (state) => check(state.messages.at(-1) as AIMessage),
});
const middleware = [checkBeforeToolsRun];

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
  check(whole);
  show(whole!);
}

async function agent() {
  const agent = createAgent({ model: name, tools: [deleteFolder], middleware });
  const result = await agent.invoke(task);
  const last = result.messages.at(-1) as AIMessage;
  console.log(last.text);
  show(last);
}

async function agentStream() {
  const agent = createAgent({ model: name, tools: [deleteFolder], middleware });
  for await (const [token, metadata] of await agent.stream(task, { streamMode: "messages" })) {
    if (metadata.langgraph_node === "model_request") {
      process.stdout.write(token.text);
    }
  }
  console.log();
}

await { plain, stream, agent, "agent-stream": agentStream }[process.argv[2]]!();
