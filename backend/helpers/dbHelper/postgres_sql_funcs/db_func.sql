-- ============================================
-- 1. ADD entries - Works for both companies when NULL
-- ============================================
CREATE OR REPLACE FUNCTION add_to_exclusion_list(
    p_values TEXT[],
    p_company TEXT,
    p_type TEXT
)
RETURNS TABLE (
    status TEXT,
    inserted_count INTEGER,
    skipped_count INTEGER,
    details JSONB
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_value TEXT;
    v_field TEXT;
    v_inserted INTEGER := 0;
    v_skipped INTEGER := 0;
    v_details JSONB := '[]'::JSONB;
    v_record JSONB;
    v_already_exists BOOLEAN;
    v_current_company TEXT;
    v_companies TEXT[];
BEGIN
    -- If company is NULL, add for both HAL and SBN
    IF p_company IS NULL THEN
        v_companies := ARRAY['HAL', 'SBN'];
    ELSE
        v_companies := ARRAY[p_company];
    END IF;
    
    -- Loop through each company
    FOREACH v_current_company IN ARRAY v_companies
    LOOP
        -- Loop through each value
        FOREACH v_value IN ARRAY p_values
        LOOP
            v_value := LOWER(TRIM(v_value));
            
            -- Determine field type
            IF v_value ~ '^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$' THEN
                v_field := 'email';
            ELSIF v_value ~ '^@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$' OR v_value ~ '^\*@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$' THEN
                v_field := 'domain';
                IF v_value ~ '^\*@' THEN
                    v_value := REGEXP_REPLACE(v_value, '^\*@', '@');
                END IF;
            ELSIF v_value ~ '^[a-zA-Z0-9._%+-]+@\*$' THEN
                v_field := 'local-part';
            ELSE
                -- Only add to details once (not per company)
                IF v_current_company = v_companies[1] THEN
                    v_skipped := v_skipped + 1;
                    v_record := jsonb_build_object(
                        'value', v_value,
                        'status', 'skipped',
                        'reason', 'Invalid format. Use: email (user@domain.com), domain (*@domain.com or @domain.com), or local-part (user@*)'
                    );
                    v_details := v_details || v_record;
                END IF;
                CONTINUE;
            END IF;
            
            -- Check if already exists for this company
            SELECT EXISTS(
                SELECT 1 FROM exclusion_list 
                WHERE value = v_value 
                AND field = v_field
                AND company = v_current_company
                AND type = p_type
                AND isactive = TRUE
            ) INTO v_already_exists;
            
            IF v_already_exists THEN
                -- Only count once if adding to both companies
                IF v_current_company = v_companies[1] THEN
                    v_skipped := v_skipped + 1;
                END IF;
                v_record := jsonb_build_object(
                    'value', v_value,
                    'field', v_field,
                    'company', v_current_company,
                    'status', 'skipped',
                    'reason', 'Already present in DB'
                );
                v_details := v_details || v_record;
            ELSE
                -- Insert for this company
                INSERT INTO exclusion_list (
                    id, 
                    subject, 
                    value, 
                    field, 
                    company, 
                    type, 
                    isactive, 
                    createdat, 
                    createdby
                ) VALUES (
                    gen_random_uuid(),
                    NULL,
                    v_value,
                    v_field,
                    v_current_company,
                    p_type,
                    TRUE,
                    NOW(),
                    NULL
                );
                
                v_inserted := v_inserted + 1;
                v_record := jsonb_build_object(
                    'value', v_value,
                    'field', v_field,
                    'company', v_current_company,
                    'status', 'inserted',
                    'reason', 'Successfully added'
                );
                v_details := v_details || v_record;
            END IF;
        END LOOP;
    END LOOP;
    
    RETURN QUERY SELECT 
        'success'::TEXT,
        v_inserted,
        v_skipped,
        v_details;
END;
$$;

-- ============================================
-- 2. GET all - Returns from both companies when NULL
-- ============================================
CREATE OR REPLACE FUNCTION get_all_exclusion_list(
    p_company TEXT,
    p_type TEXT
)
RETURNS TABLE (
    id UUID,
    subject VARCHAR(255),
    value VARCHAR(255),
    field VARCHAR(50),
    company VARCHAR(50),
    type VARCHAR(50),
    isactive BOOLEAN,
    createdat TIMESTAMP,
    createdby VARCHAR(100),
    updatedat TIMESTAMP,
    updatedby VARCHAR(100)
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT 
        el.id,
        el.subject,
        el.value,
        el.field,
        el.company,
        el.type,
        el.isactive,
        el.createdat,
        el.createdby,
        el.updatedat,
        el.updatedby
    FROM exclusion_list el
    WHERE el.isactive = TRUE
    AND (p_company IS NULL OR el.company = p_company)
    AND el.type = p_type
    ORDER BY el.createdat DESC;
END;
$$;

-- ============================================
-- 3. REMOVE entries - Removes from both companies when NULL
-- ============================================
CREATE OR REPLACE FUNCTION remove_from_exclusion_list(
    p_values TEXT[],
    p_company TEXT,
    p_type TEXT
)
RETURNS TABLE (
    status TEXT,
    removed_count INTEGER,
    not_found_count INTEGER,
    details JSONB
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_value TEXT;
    v_removed INTEGER := 0;
    v_not_found INTEGER := 0;
    v_details JSONB := '[]'::JSONB;
    v_record JSONB;
    v_delete_count INTEGER;
BEGIN
    FOREACH v_value IN ARRAY p_values
    LOOP
        v_value := LOWER(TRIM(v_value));
        
        -- Normalize domain format
        IF v_value ~ '^\*@' THEN
            v_value := REGEXP_REPLACE(v_value, '^\*@', '@');
        END IF;
        
        -- Delete (if company is NULL, deletes from both HAL and SBN)
        DELETE FROM exclusion_list
        WHERE value = v_value
        AND (p_company IS NULL OR company = p_company)
        AND type = p_type
        AND isactive = TRUE;
        
        GET DIAGNOSTICS v_delete_count = ROW_COUNT;
        
        IF v_delete_count > 0 THEN
            v_removed := v_removed + v_delete_count;
            v_record := jsonb_build_object(
                'value', v_value,
                'status', 'removed',
                'count', v_delete_count,
                'companies', CASE 
                    WHEN p_company IS NULL THEN 'HAL and SBN' 
                    ELSE p_company 
                END,
                'reason', 'Successfully deleted'
            );
        ELSE
            v_not_found := v_not_found + 1;
            v_record := jsonb_build_object(
                'value', v_value,
                'status', 'not_found',
                'reason', 'Entry not found in DB or already inactive'
            );
        END IF;
        
        v_details := v_details || v_record;
    END LOOP;
    
    RETURN QUERY SELECT 
        'success'::TEXT,
        v_removed,
        v_not_found,
        v_details;
END;
$$;

-- ============================================
-- 4. CHECK - Checks in both companies when NULL
-- ============================================
CREATE OR REPLACE FUNCTION check_exclusion_list(
    p_values TEXT[],
    p_company TEXT,
    p_type TEXT
)
RETURNS TABLE (
    value TEXT,
    is_present BOOLEAN,
    field VARCHAR(50),
    companies TEXT,
    matching_records JSONB
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_value TEXT;
    v_normalized TEXT;
    v_matching_records JSONB;
BEGIN
    FOREACH v_value IN ARRAY p_values
    LOOP
        v_normalized := LOWER(TRIM(v_value));
        
        -- Normalize domain format
        IF v_normalized ~ '^\*@' THEN
            v_normalized := REGEXP_REPLACE(v_normalized, '^\*@', '@');
        END IF;
        
        -- Get all matching records
        SELECT jsonb_agg(
            jsonb_build_object(
                'id', el.id,
                'company', el.company,
                'field', el.field
            )
        )
        INTO v_matching_records
        FROM exclusion_list el
        WHERE el.value = v_normalized
        AND (p_company IS NULL OR el.company = p_company)
        AND el.type = p_type
        AND el.isactive = TRUE;
        
        RETURN QUERY
        SELECT 
            v_value,
            COALESCE(v_matching_records IS NOT NULL, FALSE),
            (SELECT el.field FROM exclusion_list el
             WHERE el.value = v_normalized
             AND (p_company IS NULL OR el.company = p_company)
             AND el.type = p_type
             AND el.isactive = TRUE
             LIMIT 1),
            CASE 
                WHEN p_company IS NULL THEN 'HAL and SBN'
                ELSE p_company
            END,
            COALESCE(v_matching_records, '[]'::JSONB);
    END LOOP;
END;
$$;

-- ============================================
-- 5. Get exclusion entry - Checks both companies when NULL
-- ============================================
CREATE OR REPLACE FUNCTION get_exclusion_entry(
    var_emailid TEXT,
    p_company TEXT,
    p_type TEXT
)
RETURNS TABLE (
    id UUID,
    subject VARCHAR(255),
    value VARCHAR(255),
    field VARCHAR(50),
    company VARCHAR(50),
    type VARCHAR(50),
    isactive BOOLEAN,
    createdat TIMESTAMP,
    createdby VARCHAR(100),
    updatedat TIMESTAMP,
    updatedby VARCHAR(100)
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_email TEXT;
    v_domain TEXT;
    v_local_part TEXT;
BEGIN
    v_email := LOWER(TRIM(var_emailid));
    v_domain := '@' || SPLIT_PART(v_email, '@', 2);
    v_local_part := SPLIT_PART(v_email, '@', 1) || '@*';
    
    RETURN QUERY
    SELECT 
        el.id,
        el.subject,
        el.value,
        el.field,
        el.company,
        el.type,
        el.isactive,
        el.createdat,
        el.createdby,
        el.updatedat,
        el.updatedby
    FROM exclusion_list el
    WHERE el.isactive = TRUE
    AND (p_company IS NULL OR el.company = p_company)
    AND el.type = p_type
    AND (
        (el.field = 'email' AND el.value = v_email)
        OR
        (el.field = 'domain' AND el.value = v_domain)
        OR
        (el.field = 'local-part' AND el.value = v_local_part)
    );
END;
$$;