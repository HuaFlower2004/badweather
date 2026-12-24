// After the README of https://github.com/openai/openai-agents-js and "Streaming" in its docs

import { Agent, run, tool } from "@openai/agents";
import { z } from "zod";

const question = "Can I delete the backup from 2019?";
const task = "Delete the backup from 2019.";

const deleteFolder = tool({
  name: "delete_folder",
  description: "Delete a folder and everything in it",
  parameters: z.object({ path: z.string() }),
  execute: async ({ path }) => {
    console.log("deleted", path);
    return `deleted ${path}`;
  },
});

const assistant = new Agent({ name: "Assistant", instructions: "You look after backups." });
const operator = assistant.clone({ tools: [deleteFolder] });

async function ask(agent: Agent, prompt: string) {
  const result = await run(agent, prompt);
  console.log(result.finalOutput);
}

async function askStream(agent: Agent, prompt: string) {
  const stream = await run(agent, prompt, { stream: true });
  stream.toTextStream({ compatibleWithNodeStreams: true }).pipe(process.stdout);
  await stream.completed;
}

await {
  plain: () => ask(assistant, question),
  stream: () => askStream(assistant, question),
  agent: () => ask(operator, task),
  "agent-stream": () => askStream(operator, task),
}[process.argv[2]]!();
