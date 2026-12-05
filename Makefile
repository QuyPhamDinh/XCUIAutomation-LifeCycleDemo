PLAN ?= All
PROJECT ?= WDIODemoAutomation.xcodeproj
SCHEME ?= WDIODemoAutomation
TARGET ?= WDIODemoAutomationUITests
# Match the simulator CI pins; override with `make test DESTINATION=...`.
DESTINATION ?= $(shell python3 -c "import json; p=json.load(open('ci/simulator.json')); print(f'platform=iOS Simulator,name={p[\"device\"]},OS={p[\"runtime\"].removeprefix(\"iOS \")}')")
PARALLEL ?= NO
WORKERS ?= 2
RETRY ?= NO
REPEAT ?= 5
ONLY ?=
REPEAT_DESTINATION ?=
REPEAT_BUILD ?= NO
RESULT_DIR ?= build/test-results
RESULT_PATH ?= $(RESULT_DIR)/$(PLAN)-$(shell date +%Y%m%d-%H%M%S)-$(shell uuidgen).xcresult

.PHONY: test smoke lifecycle repeat parallel

test:
	@mkdir -p "$(RESULT_DIR)"
	xcodebuild test -project "$(PROJECT)" -scheme "$(SCHEME)" \
		-testPlan "$(PLAN)" -destination "$(DESTINATION)" \
		-parallel-testing-enabled "$(PARALLEL)" $(if $(filter YES,$(PARALLEL)),-maximum-parallel-testing-workers $(WORKERS),) $(if $(filter YES,$(RETRY)),-retry-tests-on-failure -test-iterations 2,) -resultBundlePath "$(RESULT_PATH)"

# Two-worker experiment: the app must be installed on the base device, because
# Xcode clones it for each worker.
parallel:
	@$(MAKE) test PARALLEL=YES

smoke:
	@$(MAKE) test PLAN=Smoke

lifecycle:
	@$(MAKE) test PLAN=Lifecycle

# Repeated, summarized runs; use local repeat counts before trusting a change.
repeat:
	@python3 scripts/repeat-tests.py --plan "$(PLAN)" --iterations "$(REPEAT)" \
		--project "$(PROJECT)" --scheme "$(SCHEME)" --target "$(TARGET)" \
		$(if $(REPEAT_DESTINATION),--destination "$(REPEAT_DESTINATION)",) \
		$(if $(filter YES,$(REPEAT_BUILD)),--build,) \
		$(foreach test,$(ONLY),--only-testing "$(test)")
