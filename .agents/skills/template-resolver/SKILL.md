---
name: template-resolver
description: "Use when: you need to find and retrieve a ticket template from Confluence based on a user's request. Keywords: find template, get template, ticket template, template search, resolve template."
---

# Template Resolver

Find and retrieve the correct ticket template from the PMT Confluence space based on a user's request.

## How It Works

This skill is backed by an automated resolver (`engine/template_resolver.py`) that runs before the LLM is called. The resolver:

1. Fetches all labels from the PMT space
2. Uses LLM to pick the label most likely to contain templates
3. Fetches pages tagged with that label
4. Uses LLM to pick the correct template page
5. Fetches the full template content

The resolved template is injected into your context automatically as a `--- TEMPLATE ---` block.

## Defaults

- Confluence space key: `PMT`

## When To Use

- User asks "find me a template for X"
- User asks "what templates are available?"
- User says "get the bug report template"
- User needs a specific ticket template before creating stories

## Your Role

Once the template is resolved and in your context:

1. Present the template title and a brief summary to the user.
2. Ask if this is the correct template.
3. If user confirms, offer to help fill it in or use it with another skill (e.g., jira-user-story-template-creator).
4. If user says it's wrong, ask them to clarify what they need.

## If Template Resolution Failed

If no `--- TEMPLATE ---` block appears in your context, it means:
- The resolver could not find a matching label or page
- An error occurred during resolution

In this case, ask the user to describe what template they need more specifically.

## Output Format

Present the template cleanly:
- Show the template title
- Show key sections/headings from the template
- Offer next steps (fill it in, create a ticket, etc.)
