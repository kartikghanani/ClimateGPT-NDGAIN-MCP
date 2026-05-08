# Improving the Performance of ClimateGPT - Team C

## Project Overview

This repository contains Team C's DAEN 690 capstone project for improving the performance of ClimateGPT by connecting it to structured ND-GAIN climate data through a Dockerized Model Context Protocol (MCP) server.

The project enables ClimateGPT to answer climate-risk and adaptation questions using verified country-level data instead of relying only on general language-model reasoning.

## Problem Statement

ClimateGPT can reason about climate topics, but many user questions require precise numeric evidence such as vulnerability scores, readiness scores, rankings, trends, and country comparisons. This project improves ClimateGPT's performance by allowing it to retrieve structured ND-GAIN data during query time.

## Dataset

The project uses the ND-GAIN Country Index.

- Coverage: 192 countries
- Time range: 1995-2023
- Core dimensions: vulnerability, readiness, and overall ND-GAIN score
- Data format: processed Parquet and runtime SQLite
- SQLite note: the SQLite database is rebuilt from Parquet and is not committed to GitHub

## Repository Structure

- server/: Main ND-GAIN MCP server implementation
- scripts/: Data processing, export, and ClimateGPT integration scripts
- data/: Raw and processed ND-GAIN data artifacts
- schema/: Unified ND-GAIN schema documentation
- tests/: Test cases and validation result files
- docs/: Tool inventory, test plans, and validation documentation
- notebooks/: EDA and supporting analysis notebooks
- Dockerfile: Docker runtime configuration
- requirements.txt: Python runtime dependencies

## System Architecture

User query -> ClimateGPT API -> Local integration harness -> SSH tunnel -> Dockerized MCP server on OpenStack VM -> ND-GAIN SQLite/Parquet data layer -> MCP tool response -> Final grounded ClimateGPT answer

## Running the MCP Server with Docker

Build the Docker image:

docker build -t ndgain-mcp .

Run the server:

docker run -d --name ndgain-mcp-server -p 8000:8000 ndgain-mcp

Check server logs:

docker logs --tail 80 ndgain-mcp-server

Expected log output:

Uvicorn running on http://0.0.0.0:8000
Server running at: http://0.0.0.0:8000/sse

## VM and Local Testing

The deployed MCP server runs on an OpenStack VM using Docker.

Open an SSH tunnel from the local machine:

ssh -L 8000:127.0.0.1:8000 kghanani@10.192.127.135

Keep the tunnel window open while running the local harness.

The local harness connects to:

http://127.0.0.1:8000/sse

## ClimateGPT Integration

The local integration script is:

scripts/climate_integrate.py

Important configuration:

MCP_SERVER_URL = http://127.0.0.1:8000/sse
CLIMATEGPT_URL = https://erasmus.ai/models/climategpt_8b_test/v1
MODEL = /cache/climategpt_8b_latest

Run the integration script:

python scripts/climate_integrate.py

Choose interactive mode:

3

Example query:

How vulnerable was India in 2023?

Expected answer:

India's vulnerability in 2023 was 0.4846. A higher vulnerability score means greater climate risk.

## MCP Tool Coverage

The server exposes 23 MCP tools for country lookup, indicator retrieval, ranking, comparison, time-series analysis, regional summaries, peer-country search, vulnerability drivers, readiness drivers, and data-status operations.

## Testing and Validation

Validation highlights:

- 23 MCP tools
- 288 validation test cases
- 87% routing accuracy across large-scale prompt testing
- 19 of 23 tools performing strongly
- 0 critical system-wide blockers remaining

## Demo Queries

- How vulnerable was India in 2023?
- How does India rank globally on vulnerability?
- Why is Bangladesh more vulnerable than India?
- What is limiting Pakistan's readiness?

## Data and GitHub Notes

The runtime SQLite database is excluded from GitHub because it is large and can be rebuilt from the processed Parquet file. Runtime logs, virtual environments, Python cache files, and local editor settings are also excluded through .gitignore.

## Team Members

- Vivek Kumar Koundinya Atchutanna - Product Owner
- Paavan Sri Phani Chinnam - Scrum Master
- Pooja Sridharan - Developer
- Dharmendra Reddy Raghuram - Developer
- Kartik Ghanani - Developer
- Devi Naga Akshitha Kondru - Developer
