# Local evidence console

## Platform

Web console for one engineer on a trusted workstation. It runs on loopback beside the document API, local model and speech adapter. All assets ship locally.

## Core task

An operator asks why a deployment behaved a certain way and checks the cited runbook passage. They can inspect runtime health, index a text document, review model-generated questions against the original text, and check a recorded question or spoken answer.

## Constraints

Show only responses and measurements from configured services. Unknown status stays unknown. Protect credentials, distinguish model output from quoted text, and never treat generated questions as approved without a reviewer. The browser handles text, selected files and audio. Server credentials stay in the local Python process.
