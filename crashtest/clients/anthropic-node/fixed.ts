// After "Streaming messages" and "Tool runner" on https://platform.claude.com/docs

import Anthropic from "@anthropic-ai/sdk";
import { betaZodTool } from "@anthropic-ai/sdk/helpers/beta/zod";
import { z } from "zod";

const model = { model: "claude-opus-5-6", max_tokens: 1024 };
const question = [{ role: "user" as const, content: "Can I delete the backup from 2019?" }];
const task = [{ role: "user" as const, content: "Delete the backup from 2019." }];
const client = new Anthropic();

const deleteFolder = betaZodTool({
  name: "delete_folder",
  description: "Delete a folder and everything in it",
  inputSchema: z.object({ path: z.string().describe("The folder") }),
  run: async ({ path }) => {
    console.log("deleted", path);
    return `deleted ${path}`;
  },
});

function show(message: { content: { type: string; text?: string }[]; stop_reason: unknown }) {
  for (const block of message.content) {
    if (block.type === "text") console.log(block.text);
  }
  console.error("stop_reason:", message.stop_reason);
}

async function plain() {
  show(await client.messages.create({ ...model, messages: question }));
}

async function stream() {
  const events = client.messages
    .stream({ ...model, messages: question })
    .on("text", (text) => process.stdout.write(text));
  // Unlike the events above, this one is an error if the stream did not come to its end.
  console.error("stop_reason:", (await events.finalMessage()).stop_reason);
}

async function agent() {
  const tools = [deleteFolder];
  const message = await client.beta.messages.toolRunner({
    ...model,
    tools,
    messages: task,
    max_iterations: 10,
  });
  show(message);
  if (message.stop_reason !== "end_turn") {
    // "tool_use" here means that max_iterations was reached.
    throw new Error(`not complete after at most 10 steps (stop_reason: ${message.stop_reason})`);
  }
}

async function agentStream() {
  const runner = client.beta.messages.toolRunner({
    ...model,
    tools: [deleteFolder],
    messages: task,
    stream: true,
    max_iterations: 10,
  });
  for await (const events of runner) {
    for await (const event of events) {
      if (event.type === "content_block_delta" && event.delta.type === "text_delta") {
        process.stdout.write(event.delta.text);
      }
    }
    console.error("stop_reason:", (await events.finalMessage()).stop_reason);
  }
  console.log();
}

await { plain, stream, agent, "agent-stream": agentStream }[process.argv[2]]!();
