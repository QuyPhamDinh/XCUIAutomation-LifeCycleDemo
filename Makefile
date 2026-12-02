PLAN ?= All
DESTINATION ?= platform=iOS Simulator,name=iPhone 16 Pro,OS=18.2
PARALLEL ?= NO
WORKERS ?= 2
RETRY ?= NO
REPEAT ?= 5
ONLY ?=
REPEAT_DESTINATION ?=
REPEAT_BUILD ?= NO
RESULT_DIR ?= build/test-results
RESULT_PATH ?= $(RESULT_DIR)/$(PLAN)-$(shell date +%Y%m%d-%H%M%S)-$(shell uuidgen).xcresult

.PHONY: test smoke lifecycle repeat

test:
	@mkdir -p "$(RESULT_DIR)"
	xcodebuild test -project WDIODemoAutomation.xcodeproj -scheme WDIODemoAutomation \
		-testPlan "$(PLAN)" -destination "$(DESTINATION)" \
		-parallel-testing-enabled "$(PARALLEL)" $(if $(filter YES,$(PARALLEL)),-maximum-parallel-testing-workers $(WORKERS),) $(if $(filter YES,$(RETRY)),-retry-tests-on-failure -test-iterations 2,) -resultBundlePath "$(RESULT_PATH)"

smoke:
	@$(MAKE) test PLAN=Smoke

lifecycle:
	@$(MAKE) test PLAN=Lifecycle

# Repeated, summarized runs; use local repeat counts before trusting a change.
repeat:
	@python3 scripts/repeat-tests.py --plan "$(PLAN)" --iterations "$(REPEAT)" \
		$(if $(REPEAT_DESTINATION),--destination "$(REPEAT_DESTINATION)",) \
		$(if $(filter YES,$(REPEAT_BUILD)),--build,) \
		$(foreach test,$(ONLY),--only-testing "$(test)")
